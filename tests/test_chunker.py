"""chunker 的验收测试：全部离线、不花钱、结果确定。

为什么这三条值得写（面试会问"你怎么测分块"）：
分块是 RAG 里唯一"错了不会报错、但效果会悄悄变差"的环节。
块切碎了检索命中率掉，块切大了答案里混进无关条款——
两者都不会抛异常，所以只能靠测试守住结构。
"""

from __future__ import annotations

from app.rag.chunker import MAX_TOKENS, estimate_tokens, split

DOC = """# 退货政策

> 这是引用块，不该进正文。

## 起算时间

自签收之日起 7 个自然日内可申请无理由退货。

## 拆封商品

个人护理类拆封后不支持无理由退货。

## 质量问题

质量问题由商家承担往返运费。
"""


def test_三个二级标题切出三块():
    chunks = split(DOC, doc_id="return_demo")

    assert len(chunks) == 3, f"应切出 3 块，实际 {len(chunks)} 块"
    # 引用块和一级标题不该混进正文
    for c in chunks:
        assert "这是引用块" not in c.text, "引用块（免责声明）被切进了正文"
        assert not c.text.startswith("# "), "标题行被当成了正文"
        assert c.text.strip(), "存在空块"


def test_每块都带可定位的heading_path():
    chunks = split(DOC, doc_id="return_demo")

    assert [c.heading_path for c in chunks] == [
        "退货政策 > 起算时间",
        "退货政策 > 拆封商品",
        "退货政策 > 质量问题",
    ], "heading_path 不对，引用就无法定位到具体条款"


def test_超长段落切成多块且相邻有重叠():
    long_body = "这是一句用来测试分块的长文本，每句十八个字。" * 120
    doc = f"# 长文档\n\n## 长节\n{long_body}"

    chunks = split(doc, doc_id="long_demo")
    assert len(chunks) >= 2, "超长段落没有被切开"

    for i, c in enumerate(chunks, start=1):
        assert c.chunk_id.endswith(f"_p{i}"), f"超长块的 id 应带 _p{i} 后缀，实际 {c.chunk_id}"
        # 允许 1.5 倍余量：一整句不能被劈开，所以单块可能略微超限
        assert estimate_tokens(c.text) <= MAX_TOKENS * 1.5, (
            f"第 {i} 块 {estimate_tokens(c.text)} token，明显超出上限 {MAX_TOKENS}"
        )

    # 重叠：前一块的结尾必须出现在后一块里，否则答案会被切断在边界上
    for prev, nxt in zip(chunks, chunks[1:]):
        tail = prev.text[-12:]
        assert tail in nxt.text, f"相邻块之间没有重叠，边界附近的内容会丢失：{tail!r}"


def test_chunk_id_重跑一致():
    """id 稳定是引用能对上号的前提。同一篇文档跑两次，id 必须完全相同。"""
    first = [c.chunk_id for c in split(DOC, doc_id="return_demo")]
    second = [c.chunk_id for c in split(DOC, doc_id="return_demo")]
    assert first == second
    assert len(set(first)) == len(first), "chunk_id 有重复，引用会串号"
