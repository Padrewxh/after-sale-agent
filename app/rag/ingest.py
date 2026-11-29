"""入库：解析 → 分块 → 分词 → 建 BM25 索引 → 落盘。

用法：
    .venv/Scripts/python -m app.rag.ingest

为什么用 BM25 而不是向量（面试会问）：
40 篇文档约 120 个 chunk，且内容全是精确术语（15 天、首重 1kg、90 天）。
BM25 对这种"关键词必须命中"的场景天然更强，而且零额外依赖、零调用成本、可复现。
向量检索等到文档量上千、或用户问法极度口语化时再上，收益才明显。

★ 需要你改的地方：DOMAIN_WORDS（见文件末尾说明）
"""

from __future__ import annotations

import asyncio
import logging
import pickle
from pathlib import Path
from typing import Any

import jieba
from rank_bm25 import BM25Okapi

from app.config import BASE_DIR
from app.rag.chunker import Chunk, split

logger = logging.getLogger(__name__)

POLICY_DIR = BASE_DIR / "data" / "policies"
INDEX_DIR = BASE_DIR / "data" / "index"
INDEX_FILE = INDEX_DIR / "bm25.pkl"

# ──────────────────────────────────────────────────────────────
# ★ 领域词典：不加这些词，jieba 会把它们切碎
#   "七天无理由" → 七天 / 无 / 理由   ← 检索时"无理由"这个词就不存在了
# 这是决定检索效果最直接的一个旋钮，比调 BM25 参数有用得多。
# 你来做：跑完 10 条 query 后，把没命中的那几个关键词补进来。
# ──────────────────────────────────────────────────────────────
DOMAIN_WORDS = [
    "七天无理由", "无理由退货", "运费险", "首重", "超重", "保价", "丢件",
    "以旧换新", "三包", "延保", "发票补开", "价格保护", "价保",
    "签收", "揽收", "派送", "中转", "拒收", "拦截", "预售", "定金",
    "退货运费", "往返运费", "二次销售", "拆封", "未拆封",
]


_DICT_READY = False


def init_jieba() -> None:
    """加载领域词典。幂等：重复调用不会重复 add_word。

    ★ 必须保证"建索引"和"查询"用同一套词典。
    只在 build_index 里调用的写法，会让查询侧退回默认词典，
    于是"退货运费"在建索引时是一个词、查询时被切成"货运费"，匹配全乱。
    这是 RAG 里最隐蔽的一类 bug：代码看着都对，只是两边口径不一致。
    """
    global _DICT_READY
    if _DICT_READY:
        return
    for word in DOMAIN_WORDS:
        jieba.add_word(word)
    _DICT_READY = True


def tokenize(text: str) -> list[str]:
    """中文分词。丢掉单字和纯空白——单字对 BM25 几乎只贡献噪声。"""
    init_jieba()          # ← 关键：tokenize 自己保证词典就绪，不依赖调用方
    return [t for t in jieba.lcut(text) if t.strip() and (len(t) > 1 or t.isdigit())]


def build_index(policy_dir: Path = POLICY_DIR) -> dict[str, Any]:
    """全量重建索引。数据量小（120 块），不做增量，每次重建最省心。"""
    init_jieba()

    files = sorted(policy_dir.glob("*.md"))
    if not files:
        raise FileNotFoundError(f"{policy_dir} 下没有 .md 文档，先写政策文档")

    chunks: list[Chunk] = []
    for f in files:
        chunks.extend(split(f.read_text(encoding="utf-8"), doc_id=f.stem))

    # 关键：把 heading_path 一起放进索引文本。
    # 否则"拆封能不能退"这种问法命中不到标题里的"拆封"，只命中正文里的同义词。
    corpus = [tokenize(f"{c.heading_path} {c.text}") for c in chunks]
    bm25 = BM25Okapi(corpus)

    payload = {"chunks": chunks, "corpus": corpus, "bm25": bm25, "docs": len(files)}
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    INDEX_FILE.write_bytes(pickle.dumps(payload))
    logger.info("索引已建 docs=%d chunks=%d", len(files), len(chunks))

    return {"docs": len(files), "chunks": len(chunks), "file": str(INDEX_FILE)}


def load_index() -> dict[str, Any] | None:
    """读索引。调用方（retriever）应该在模块级缓存一次，别每次请求都读盘。"""
    if not INDEX_FILE.exists():
        return None
    return pickle.loads(INDEX_FILE.read_bytes())


async def ingest_dir(path: Path) -> int:
    """返回入库的 chunk 数量（技术方案要求的签名）。"""
    stats = build_index(path)
    return int(stats["chunks"])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    result = build_index()
    print(f"文档 {result['docs']} 篇 / chunk {result['chunks']} 个")
    print(f"索引已存 {result['file']}")
