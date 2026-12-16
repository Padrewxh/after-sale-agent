"""意图分类 + 置信度。

签名约定（来自技术方案 §2 模块 #2）：
    classify(message, history) -> Intent

验收标准：
- 6 分类：order_query / policy_qa / refund / complaint / chitchat / handoff
- confidence < settings.handoff_confidence_threshold(0.6) -> 走转人工确认
- 强规则短路（命中「人工」「投诉」），不进模型，省 token 也保稳定

设计要点（面试会被问）：
1. 解析单独抽成 _parse()，因为它要能脱离网络单测——模型输出是"不可信输入"，
   而不可信输入的解析必须有测试，否则线上第一次格式抖动就崩。
2. _parse() 永远不抛异常：解析失败兜底 handoff / 0.0。
   理由：一个畸形 JSON 不该让整个会话崩掉，而 handoff 是最安全的结果。
3. 规则短路在调模型之前，命中就返回 → 实测从 2.6s 降到 0.0s。
"""

from __future__ import annotations

import re

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Literal

from app.core.prompts import PROMPTS
from app.llm.client import chat

logger = logging.getLogger(__name__)

IntentLabel = Literal[
    "order_query", "policy_qa", "refund", "complaint", "chitchat", "handoff"
]

# 运行时校验用的集合：Literal 只是类型提示，Python 不会拦中文标签
VALID_LABELS = frozenset(
    {"order_query", "policy_qa", "refund", "complaint", "chitchat", "handoff"}
)


@dataclass
class Intent:
    label: IntentLabel
    confidence: float
    slots: dict[str, Any] = field(default_factory=dict)


# 强规则：这几类意图是确定的，不该花 token 问模型
_RULE_HANDOFF = ("人工", "转客服", "找你们领导", "转接")
_RULE_COMPLAINT = ("投诉", "举报", "12315")

# 含明确实体（订单号 / 手机尾号 / 物流单号）→ 一定是查单，不该因为"话说得短"就转人工。
# 实测："我手机尾号 1010 的订单" 置信度只有 0.50，低于阈值 0.6 被 E1 转人工，
# 结果用户明明给了线索却被告知"没能理解"。有实体的查询用规则兜底，比调阈值可靠。
_RULE_ENTITY = (re.compile(r"SO\d{8,}"), re.compile(r"尾号\s*\d{3,}"), re.compile(r"ZTO\d+|[A-Z]{2,4}\d{8,}"))


def _strip_to_json(raw: str) -> str:
    """把模型输出洗成一段能被 json.loads 吃下去的文本。

    模型常见的四种毛病，在这里统一处理：
      1. 用 ```json ... ``` 包裹
      2. 前面加"好的，分类如下："这类废话
      3. 后面追一句"如需进一步帮助请告诉我"
      4. 前后有换行和空白
    """
    text = (raw or "").strip()

    # 剥 markdown 围栏：```json\n{...}\n```
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]        # 丢掉 ```json 这一行
        text = text.rstrip()
        if text.endswith("```"):
            text = text[:-3]

    # 只保留第一个 { 到最后一个 } 之间的内容
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        text = text[start : end + 1]

    return text.strip()


def _parse(raw: str) -> Intent:
    """模型输出 → Intent。**任何情况下都不抛异常**，失败就兜底 handoff / 0.0。

    为什么兜底是 handoff 而不是猜一个最近似的标签：
    分类失败说明"我们不知道用户要什么"，此时的正确动作是把球踢给人，
    而不是让系统带着错误的意图继续往下走（那会调用错的工具、给错的答案）。
    """
    try:
        data = json.loads(_strip_to_json(raw))
    except (json.JSONDecodeError, TypeError):
        logger.warning("intent 解析失败，兜底 handoff | raw=%r", (raw or "")[:200])
        return Intent(label="handoff", confidence=0.0)

    if not isinstance(data, dict):
        logger.warning("intent 不是 JSON 对象，兜底 handoff | raw=%r", (raw or "")[:200])
        return Intent(label="handoff", confidence=0.0)

    label = str(data.get("label") or "").strip()
    if label not in VALID_LABELS:
        # 典型情况：模型给了中文标签"物流查询"
        logger.warning("intent 标签非法 %r，兜底 handoff | raw=%r", label, (raw or "")[:200])
        return Intent(label="handoff", confidence=0.0)

    try:
        confidence = float(data.get("confidence") or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    # 防模型给出 1.5 / -0.2 / "0.9" 之外的怪值
    confidence = min(max(confidence, 0.0), 1.0)

    slots = data.get("slots")
    if not isinstance(slots, dict):
        slots = {}

    return Intent(label=label, confidence=confidence, slots=slots)


async def classify(message: str, history: list[dict] | None = None) -> Intent:
    # ① 强规则短路：命中就不调模型（实测 2.6s → 0.0s）
    if any(k in message for k in _RULE_HANDOFF):
        return Intent(label="handoff", confidence=1.0)
    if any(k in message for k in _RULE_COMPLAINT):
        return Intent(label="complaint", confidence=1.0)
    if any(r.search(message) for r in _RULE_ENTITY):
        return Intent(label="order_query", confidence=0.95)

    # ② 调模型。把最近两轮带进去：
    #    "可以" / "好的" / "那第二个呢" 这类短回复脱离上文根本无法分类
    #    （模型只能给出 0.35 的 handoff，然后触发 E1 转人工——实测踩过）。
    msgs: list[dict] = [{"role": "system", "content": PROMPTS["intent_classify"]}]
    if history:
        msgs.extend(history[-2:])
    msgs.append({"role": "user", "content": message})
    resp = await chat(msgs)

    # ③ 解析（容错都在 _parse 里）
    return _parse(resp.content)
