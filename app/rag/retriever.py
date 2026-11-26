"""混合检索：BM25 + 向量 + RRF 融合 + rerank。

验收标准（技术方案 §2 模块 #12）：
- search(query, top_k=5)，RRF k=60，融合后 rerank 取最终 top5
- 单次延迟 < 400ms（本地数据量下必须做到，做不到先查是不是每块都算了 embedding）
"""

from __future__ import annotations

from app.rag.chunker import Chunk


async def search(query: str, top_k: int = 5) -> list[Chunk]:
    raise NotImplementedError("Day5 实现：关键词召回 + 向量召回 + RRF")
