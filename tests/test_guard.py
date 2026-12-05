"""guard 的单元测试：全部离线、不花钱、结果确定。

这些测试守的是"引用校验不会误伤"这件事。
误伤的后果比漏判严重：一旦好回答被大面积降级，你就只能把这个开关关掉。
"""

from __future__ import annotations

from app.core.guard import check

CITES = [
    {"index": 1, "chunk_id": "c1", "title": "退货政策 > 耳机", "score": 9.9},
    {"index": 2, "chunk_id": "c2", "title": "运费政策 > 退货运费", "score": 8.1},
]


def test_有引用且编号合法_通过():
    r = check("耳机拆封后 15 天内可退[1]。", CITES)
    assert r.ok is True
    assert r.support_rate == 1.0
    assert r.total_claims == 1
    assert r.bad_refs == []


def test_断言无引用_不通过():
    r = check("耳机拆封后 15 天内可退。", CITES)
    assert r.ok is False
    assert r.support_rate == 0.0
    assert r.unsupported


def test_引用不存在的编号_硬错误():
    r = check("可以退[3]。", CITES)
    assert r.ok is False
    assert r.bad_refs == [3]


def test_客套话不算断言():
    r = check("好的，我帮您查一下。", CITES)
    assert r.ok is True
    assert r.total_claims == 0
    assert r.support_rate == 1.0


def test_分号长句_引用标在末尾不应误伤():
    """回归测试：曾经 guard 复用 chunker 的切句（按 ；切），
    导致分号前半句被判"无引用"，好回答被降级。

    政策文本常用分号连接分句、引用只标在整句末尾，所以 guard 必须只按句末标点切。
    """
    text = "耳机拆封后 15 个自然日内仍可退，需保留原包装；超过 15 天不再受理[1]。"
    r = check(text, CITES)
    assert r.ok is True, f"被误伤了：unsupported={r.unsupported}"
    assert r.support_rate == 1.0


def test_一句话有引用一句话没有_按比例判():
    """0.5 支持率：通过但记警告（2026-12-05 改口径）。

    改前：不支持率 0.5 > 0.25 → 不通过 → 整段降级成"我需要核实"。
    改后：0.4 ≤ 0.5 < 0.75 → 通过 + warning，不降级。

    理由：缺一两句引用是"不够严谨"，不是"编造依据"。
    用最重的惩罚处理最轻的问题，结果是用户拿不到本来正确的答案。
    """
    text = "耳机拆封后 15 天内可退[1]。退货运费由买家承担。"
    r = check(text, CITES)
    assert r.total_claims == 2
    assert r.cited_claims == 1
    assert r.support_rate == 0.5
    assert r.ok is True
    assert r.warning is True


def test_通篇无引用必须拦截():
    """一个引用都没有 = 完全没有依据，必须拦。

    注意：按"引用段"判定后，支持率是离散值（0 / 0.5 / 0.67 / 0.75 / 1.0）——
    因为中间句子会并入后面带引用的段，只有"尾部段"可能没引用。
    所以 hard_floor=0.4 实际等价于"只有 0 才拦"，这正是想要的效果：
    整段没引用 → 拦；尾部少一句引用 → 只警告。
    """
    text = "耳机拆封后 15 天内可退。退货运费由买家承担 12 元。"
    r = check(text, CITES)
    assert r.support_rate == 0.0
    assert r.ok is False


def test_硬错误优先于支持率():
    """引用了不存在的编号：即使其它句子都规范，也必须拦。"""
    text = "耳机拆封后 15 天内可退[1]。运费由买家承担 12 元[9]。"
    r = check(text, CITES)
    assert r.bad_refs == [9]
    assert r.ok is False


def test_免责引导句不需要引用():
    """真实误伤回归：这句话含"运费"二字，曾被判为断言，导致准确回答被整段降级。"""
    from app.core.guard import _is_claim
    assert _is_claim("具体赔付金额要以您这单的运费险条款为准；如需核算，建议转人工。") is False


def test_含数字的免责句仍算断言():
    from app.core.guard import _is_claim
    assert _is_claim("运费按 12 元/单收取，具体以页面为准。") is True


def test_引用标在段尾_应覆盖前面的句子():
    """回归：模型习惯"一段说完末尾标一次引用"，按句判定会把前面几句判成无依据。"""
    text = (
        "耳机拆封后 15 个自然日内仍可退，需保留原包装和配件，缺件按价格扣款再退款。"
        "超过 15 天就不受理了[1]。"
    )
    r = check(text, CITES)
    assert r.ok is True, f"被误伤了：{r.unsupported}"
    assert r.support_rate == 1.0


def test_整段没引用仍然判错():
    text = "耳机拆封后 15 天内可退。退货运费由买家承担 12 元。"
    r = check(text, CITES)
    assert r.ok is False


def test_没有引用来源时跳过校验():
    """订单类回答不查知识库，不该被要求引用。

    模型偶尔会凭空写 [1]，那是小瑕疵；若按硬错误处理，整段回答会降级成
    "我需要核实"——用户明明问的是订单状态。
    """
    from app.core.guard import check_or_skip

    r = check_or_skip("订单 SO20261102011 已签收，金额 655.5 元。", [])
    assert r.ok is True
    assert r.skipped is True


def test_有引用来源时仍然校验():
    from app.core.guard import check_or_skip

    r = check_or_skip("耳机拆封后 15 天内可退。", CITES)
    assert r.skipped is False
    assert r.ok is False          # 有来源却没引用，该判不通过
