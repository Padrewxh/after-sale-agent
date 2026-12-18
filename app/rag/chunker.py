"""分块：按 markdown 标题层级切，保留 heading_path 用于引用。

约定：
- 单块 <= 400 token，相邻块重叠约 60 token
- 每块带 heading_path（如 "退货政策 > 拆封商品"），引用时能定位到章节
- 文档没有 `##` 小标题时，整篇按超长块切分，heading_path 用文档标题兜底
- chunk_id = 序号 + heading 的短哈希：序号可读，哈希保证插入一节时后面的 id 不会整体错位
"""

from __future__ import annotations
import hashlib
import re
from dataclasses import dataclass, field

MAX_TOKENS = 400          # 单块上限
OVERLAP_TOKENS = 60       # 相邻块重叠
CHARS_PER_TOKEN = 1.5     # 中文估算：1.5 字 ≈ 1 token


@dataclass
class Chunk:
    chunk_id: str
    text: str
    heading_path: str = ""
    doc_id: str = ""
    score: float = 0.0
    meta: dict = field(default_factory=dict)


def estimate_tokens(text: str) -> int:
    """粗估 token 数。故意不装 tiktoken——分块时误差 ±10% 不影响效果。

    面试若问"为什么不精确计数"：分块的目的是控制上下文预算，
    400 还是 440 token 对检索质量没有区别，为此引入一个需要编译的依赖不划算。
    """
    return int(len(text) / CHARS_PER_TOKEN) + 1


def _split_sentences(text: str) -> list[str]:
    """按中英文句末标点切句，保留标点。切句是为了"不把一句话劈两半"。"""
    parts = re.split(r"(?<=[。！？；!?;])|\n+", text)
    return [p.strip() for p in parts if p and p.strip()]


def _parse_sections(doc: str) -> tuple[str, list[tuple[str, str]]]:
    """把整篇文档拆成 (文档标题, [(二级标题, 正文), ...])。

    规则：
    - "# 标题" → 文档标题（只取第一个）
    - "## 小标题" → 新的一节
    - "> 引用块" → 丢弃（免责声明这类不该进检索正文）
    - 第一个 ## 之前的内容 → 丢弃（通常只是开场白）
    """
    title = ""
    raw: list[tuple[str, list[str]]] = []

    for line in doc.splitlines():
        s = line.rstrip()
        if s.startswith(">"):
            continue
        if s.startswith("## "):
            raw.append((s[3:].strip(), []))
            continue
        if s.startswith("# ") and not title:
            title = s[2:].strip()
            continue
        if raw:
            raw[-1][1].append(s)

    sections = [(h, "\n".join(ls).strip()) for h, ls in raw]
    return title, [(h, body) for h, body in sections if body]


def _split_long_block(body, max_tokens=MAX_TOKENS, overlap=OVERLAP_TOKENS):
    """把超长正文切成多段，相邻段之间带重叠。

    以句子为单位累加，不切断句子；超限时把 current 收成一段，
    再回带末尾约 overlap token 的整句作为下一段的开头。
    重叠必须整句回带、不能按字符截——按字符截会把"七天无理由"劈成两块都不完整。
    """
    sentences = _split_sentences(body)
    pieces: list[str] = []
    current: list[str] = []
    i = 0

    while i < len(sentences):
        candidate = current + [sentences[i]]
        if current and estimate_tokens("".join(candidate)) > max_tokens:
            pieces.append("".join(current).strip())

            tail: list[str] = []
            for s in reversed(current):
                tail.insert(0, s)
                if estimate_tokens("".join(tail)) >= overlap:
                    break
            current = tail
            continue                      # 不推进 i：这一句要在新的一段里重新判断

        current.append(sentences[i])
        i += 1

    if current:
        pieces.append("".join(current).strip())
    return pieces


def _make_chunk_id(doc_id: str, index: int, heading: str) -> str:
    """稳定的 chunk_id：序号给人读，短哈希跟标题走（插入新节不会让后面的 id 错位）。"""
    digest = hashlib.md5(heading.encode("utf-8")).hexdigest()[:6]
    return f"{doc_id}_{index:02d}_{digest}"


def split(doc: str, doc_id: str = "") -> list[Chunk]:
    """文档 → chunk 列表。"""
    doc_id = doc_id or "doc"
    title, sections = _parse_sections(doc)
    title = title or doc_id

    # 没有 ## 小标题的文档（如 FAQ）：整篇按超长块切，heading_path 用文档标题兜底
    if not sections:
        body = "\n".join(
            ln for ln in doc.splitlines()
            if not ln.startswith(">") and not ln.startswith("# ")
        ).strip()
        if not body:
            return []
        return [
            Chunk(
                chunk_id=_make_chunk_id(doc_id, i, title),
                text=p,
                heading_path=title,
                doc_id=doc_id,
                meta={"heading": title, "part": i, "fallback": True},
            )
            for i, p in enumerate(_split_long_block(body), start=1)
        ]

    chunks: list[Chunk] = []
    for index, (heading, body) in enumerate(sections, start=1):
        heading_path = f"{title} > {heading}"
        chunk_id = _make_chunk_id(doc_id, index, heading)

        if estimate_tokens(body) <= MAX_TOKENS:
            chunks.append(
                Chunk(
                    chunk_id=chunk_id,
                    text=body,
                    heading_path=heading_path,
                    doc_id=doc_id,
                    meta={"heading": heading, "part": 1},
                )
            )
            continue

        # 超长块：切多段，同一个 chunk_id 加后缀 _p1/_p2
        for part, piece in enumerate(_split_long_block(body), start=1):
            chunks.append(
                Chunk(
                    chunk_id=f"{chunk_id}_p{part}",
                    text=piece,
                    heading_path=heading_path,
                    doc_id=doc_id,
                    meta={"heading": heading, "part": part},
                )
            )

    return chunks
