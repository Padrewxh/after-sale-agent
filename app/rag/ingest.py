"""入库：解析 -> 分块 -> 向量化 -> 写向量库。

验收标准：
- 支持 md / txt 起步，pdf 后置
- 重复入库要能识别（用 doc_id + content_hash 去重），否则检索结果会重复
"""

from __future__ import annotations

from pathlib import Path


async def ingest_dir(path: Path) -> int:
    """返回入库的 chunk 数量。"""
    raise NotImplementedError("Day5 实现：批量入库")
