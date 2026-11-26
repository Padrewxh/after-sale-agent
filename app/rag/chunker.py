"""分块：按 markdown 标题层级切，保留 heading_path 用于引用。

验收标准（技术方案 §2 模块 #11）：
- 单块 <= 400 token，相邻块重叠 60 token
- 每块带 heading_path（如 "售后政策 > 退换货 > 七天无理由"），引用时能定位到章节
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Chunk:
    chunk_id: str
    text: str
    heading_path: str = ""
    doc_id: str = ""
    score: float = 0.0
    meta: dict = field(default_factory=dict)


def split(doc: str, doc_id: str = "") -> list[Chunk]:
    raise NotImplementedError("Day5 实现：按标题层级分块 + 重叠窗口")
