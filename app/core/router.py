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
    raise NotImplementedError("Day2 实现：意图分类")
