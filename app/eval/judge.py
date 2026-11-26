"""LLM-as-judge：答案正确性 + 引用支持度判定。

注意：judge 自己也是模型，会有偏差。写报告时必须说明 judge 的模型与判定标准，
否则消融数据没法自证（面试会问这个）。
"""

from __future__ import annotations

from typing import Any


async def judge_answer(question: str, answer: str, gold: str | None = None) -> dict[str, Any]:
    """返回 {"correct": bool, "score": float, "reason": str}"""
    raise NotImplementedError("Day8 实现：答案判定")


async def judge_citation(answer: str, chunks: list[dict]) -> dict[str, Any]:
    """返回 {"supported_ratio": float, "unsupported": [句子]}"""
    raise NotImplementedError("Day8 实现：引用支持度判定")
