"""上下文组装 GSSC：Gather - Select - Structure - Compress。

签名约定（技术方案 §2 模块 #4）：
    build(intent, memory, retrieved) -> list[Message]

验收标准：
- 五分区：Role / Task / Evidence / Context / Output
- 总 token 不超预算；超了先砍 Evidence 里低分块，不砍 Task 和 Output 约束
"""

from __future__ import annotations

from typing import Any


def build(intent: Any, memory: tuple[str, list[dict]], retrieved: list[Any]) -> list[dict]:
    """Day3 实现。输出直接给 llm.client.chat() 用。"""
    raise NotImplementedError("Day3 实现：上下文分区组装")
