"""幻觉治理：引用校验、敏感词、金额阈值。

签名约定（技术方案 §2 模块 #13）：
    check_citations(answer, chunks) -> (ok, unsupported_sentences)

验收标准：
- 答案里每个 [n] 都必须能对上真实 chunk，对不上即视为不支持
- 不支持率 > settings.citation_unsupported_threshold(0.25) -> 触发一次重写
- 重写后仍不达标 -> 降级为「未找到依据」，不允许硬答
"""

from __future__ import annotations

from typing import Any


def check_citations(answer: str, chunks: list[Any]) -> tuple[bool, list[str]]:
    """Day4 实现。先做纯规则（正则抽 [n] + index 比对），不够再上模型判定。"""
    raise NotImplementedError("Day4 实现：引用支持度校验")
