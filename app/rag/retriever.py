"""检索：BM25 关键词召回（第一阶段）。

今天是纯 BM25。Week2 再加向量召回 + RRF 融合，接口保持不变，只换内部实现——
这就是为什么 search() 一开始就设计成 async 且返回 list[Chunk]：
以后换实现，调用方（tools/policy.py）一行都不用改。

验收标准（技术方案 §2 模块 #12 的第一阶段）：
- search(query, top_k=5) 返回按分数降序的 Chunk
- 单次延迟 < 400ms
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from app.rag.chunker import Chunk
from app.rag.ingest import load_index, tokenize


@lru_cache(maxsize=1)
def _index() -> dict[str, Any] | None:
    """索引只加载一次。每次请求都读 40MB pkl 的写法，延迟会直接翻十倍。"""
    return load_index()


def _reset_cache() -> None:
    """重建索引后必须调这个，否则一直用旧索引（调试时会以为改了没生效）。"""
    _index.cache_clear()


async def search(query: str, top_k: int = 5) -> list[Chunk]:
    index = _index()
    if not index:
        return []

    tokens = tokenize(query)
    if not tokens:
        return []

    scores = index["bm25"].get_scores(tokens)
    ranked = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:top_k]

    results: list[Chunk] = []
    for i in ranked:
        # 分数为 0 = 一个词都没命中，返回它只会污染上下文
        if scores[i] <= 0:
            continue
        c: Chunk = index["chunks"][i]
        results.append(
            Chunk(
                chunk_id=c.chunk_id,
                text=c.text,
                heading_path=c.heading_path,
                doc_id=c.doc_id,
                score=round(float(scores[i]), 3),
                meta=c.meta,
            )
        )
    return results
