"""意图分类 + 置信度。

签名约定（来自技术方案 §2 模块 #2）：
    classify(message, history) -> Intent

验收标准：
- 6 分类：order_query / policy_qa / refund / complaint / chitchat / handoff
- confidence < settings.handoff_confidence_threshold(0.6) -> 走转人工确认
- 强规则短路（命中「人工」「投诉」），不进模型，省 token 也保稳定
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

IntentLabel = Literal[
    "order_query", "policy_qa", "refund", "complaint", "chitchat", "handoff"
]
@dataclass
class Intent:
    label: IntentLabel
    confidence: float
    slots: dict[str, Any] = field(default_factory=dict)
async def classify(message: str, history: list[dict] | None = None) -> Intent:
    """Day2 实现。先在 prompts.py 里写分类提示词，要求模型只输出 JSON。"""
import json

from app.core.prompts import PROMPTS
from app.llm.client import chat

_RULE_HANDOFF = ("人工", "转客服", "找你们领导", "转接")
_RULE_COMPLAINT = ("投诉", "举报", "12315")


async def classify(message: str, history: list[dict] | None = None) -> Intent:
    # ① 强规则短路：这两类意图是确定的，不该花 token 问模型
    if any(k in message for k in _RULE_HANDOFF):
        return Intent(label="handoff", confidence=1.0)
    if any(k in message for k in _RULE_COMPLAINT):
        return Intent(label="complaint", confidence=1.0)

    # ② 调模型
    resp = await chat([
        {"role": "system", "content": PROMPTS["intent_classify"]},
        {"role": "user", "content": message},
    ])

    # ③ 第一版先直接解析，容错留到第二版
    data = json.loads(resp.content)
    return Intent(
        label=data["label"],
        confidence=float(data["confidence"]),
        slots=data.get("slots") or {},
    )



