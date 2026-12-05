"""幻觉治理：引用校验。

签名约定（技术方案 §2 模块 #13）：
    check(answer, citations) -> GuardResult
    check_citations(answer, chunks) -> (ok, unsupported_sentences)   # 兼容旧签名

只做规则判定，能抓两类问题：
  1. 引用了不存在的编号（硬错误，直接不通过）
  2. 断言了事实却没带引用（软问题，按不支持率阈值判）

不做的：判断"引用的那条内容是否真的支持这句话"（语义蕴含）。
为什么不做：需要 LLM judge，贵且不稳定；而且没有评测集时无法证明它比规则好。留 Week2。

一个关键分工（写的时候踩到的）：
  · 编号是否合法 → 对**所有**句子检查。因为"可以退[3]。"里没有数字也没有规则词，
    _is_claim 会判它不是断言；如果只在断言句里查编号，这条硬错误就被漏掉了。
  · 是否"该引用却没引用" → 只对断言句检查。否则"好的，我帮您查一下"也会被判无依据。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.config import settings

# 不复用 chunker._split_sentences。原因（踩过）：
# chunker 按「。！？；」切，因为分块要细；但政策文本常用分号连接两个分句、
# 引用只标在整句末尾。按分号切会把前半句当成"无引用的断言"，误判大量好回答。
# 所以 guard 只按句末标点切——同一份文本，两个模块需要的句子粒度不同。
_SENT_RE = re.compile(r"(?<=[。！？!?])|\n+")
CITE_RE = re.compile(r"\[(\d+)\]")

# 一句话里出现这些，就当它"断言了事实"，必须有引用
NUMBER_HINT = re.compile(r"\d+\s*(天|小时|元|kg|公斤|个月|个工作日|次|%|周)")
RULE_WORDS = (
    "退货", "退款", "换货", "运费", "保修", "赔付", "期限", "时效",
    "承担", "包邮", "发票", "补开", "无理由", "拆封",
)

# 免责 / 引导句式：不给具体规则，不该被要求引用（含具体数字的除外）
# 真实误伤案例："具体赔付金额要以您这单的运费险条款为准；如需核算，建议转人工。"
# 它含"运费"两个字，被 RULE_WORDS 子串匹配命中，导致整个好回答被降级。
DISCLAIMER_HINTS = ("为准", "建议", "如需", "请确认", "请提供", "具体以", "转人工")

# 客套话 / 引导语，不该被要求带引用
CHITCHAT_HINT = (
    "您好", "你好", "好的", "请稍等", "建议您", "方便的话", "需要的话",
    "我帮您", "我可以帮", "如需", "请问",
)


def _split_for_citation(text: str) -> list[str]:
    """按句末标点切句（不含分号）。分块要细，引用校验要粗——粒度不同。"""
    return [p.strip() for p in _SENT_RE.split(text or "") if p and p.strip()]


@dataclass
class GuardResult:
    ok: bool
    support_rate: float          # 带有效引用的断言句 / 全部断言句
    total_claims: int
    cited_claims: int
    unsupported: list[str] = field(default_factory=list)
    bad_refs: list[int] = field(default_factory=list)
    warning: bool = False        # 通过但有轻微问题（缺引用），只记日志不降级
    skipped: bool = False        # 没有引用来源，无从校验（订单类回答）


def _is_claim(sentence: str) -> bool:
    """这句话是不是在"断言事实"（因此应该带引用）。

    偏保守：宁漏不误。
    误判成 claim 的代价是支持率虚低、好答案被拦（用户白等）；
    漏判的代价是可能放过一句无依据的断言——后者更难发现，但前者的伤害更广。
    """
    s = sentence.strip()
    if not s:
        return False

    # 先排除客套/引导语：它们常含"我帮您""请稍等"，不该被要求引用
    if any(h in s for h in CHITCHAT_HINT) and not any(w in s for w in RULE_WORDS):
        return False

    # 免责/引导句：没有给出具体规则，不要求引用；但含具体数字时仍算断言
    if any(d in s for d in DISCLAIMER_HINTS) and not NUMBER_HINT.search(s):
        return False

    # 有具体数字（7 天 / 48 小时 / 12 元 / 1kg）→ 硬断言
    if NUMBER_HINT.search(s):
        return True

    # 有规则词（退货 / 运费 / 保修 / 赔付 / 时效…）→ 断言
    if any(w in s for w in RULE_WORDS):
        return True

    return False


def _segments(sentences: list[str]) -> list[tuple[str, list[int]]]:
    """按"引用的作用范围"把句子分组。

    规则：遇到带 [n] 的句子时，把它**和它前面所有尚未归属的句子**归为一段。
    因为人写回答的习惯是"一段话说完整，末尾标一次引用"，而读者也是这么理解的。

    实测反例（不分组就会误伤）：
        [2] 耳机拆封后 15 个自然日内仍可退，需保留原包装…再退款。
        [3] 超过 15 天就不受理了 [1]。      ← 引用标在这里
    按句判定会认为第 2 句无依据；按段判定则第 2、3 句共用 [1]，正确。
    """
    segs: list[tuple[str, list[int]]] = []
    buf: list[str] = []
    for sentence in sentences:
        refs = [int(x) for x in CITE_RE.findall(sentence)]
        buf.append(sentence)
        if refs:
            segs.append(("".join(buf), refs))
            buf = []
    if buf:
        segs.append(("".join(buf), []))
    return segs


def check(answer: str, citations: list[dict[str, Any]]) -> GuardResult:
    valid = {int(c["index"]) for c in citations if c.get("index") is not None}
    segments = _segments(_split_for_citation(answer))


    claims = 0
    cited = 0
    unsupported: list[str] = []
    bad_refs: list[int] = []

    for text, refs in segments:
        # ① 编号合法性：所有段都查（错编号是硬错误，与是否断言无关）
        invalid = [r for r in refs if r not in valid]
        if invalid:
            bad_refs.extend(invalid)
            unsupported.append(text.strip()[:60])
            continue

        # ② 这一段算不算"断言了事实"：段内任一句是断言，整段就需要引用
        sentences = _split_for_citation(text)
        if not any(_is_claim(sent) for sent in sentences):
            continue                      # 客套/免责段，不要求引用

        claims += 1
        if refs:
            cited += 1
        else:
            unsupported.append(text.strip()[:60])

    support_rate = (cited / claims) if claims else 1.0

    # 三级判定（为什么分级：惩罚要和后果匹配）
    #   硬错误（引用了不存在的编号）→ 必须拦，因为是"假依据"
    #   支持率 < hard_floor      → 几乎没依据，拦
    #   hard_floor ≤ rate < warn_floor → 缺一两句引用，只记警告
    # 单阈值的问题：0.6~0.75 之间的回答会随措辞在"通过/降级"之间摆动 → flaky 40%
    if bad_refs or support_rate < settings.citation_hard_floor:
        ok = False
    else:
        ok = True
    warning = ok and support_rate < settings.citation_warn_floor

    return GuardResult(
        ok=ok,
        support_rate=round(support_rate, 3),
        total_claims=claims,
        cited_claims=cited,
        unsupported=unsupported,
        bad_refs=sorted(set(bad_refs)),
        warning=warning,
    )


def check_or_skip(answer: str, citations: list[dict[str, Any]]) -> GuardResult:
    """没有引用来源时跳过校验。

    为什么需要：订单类回答（"已签收，金额 655.5"）根本不查知识库，
    此时去校验引用等于"要求它引用不存在的东西"。
    模型偶尔仍会凭空写个 [1]，那是小瑕疵，不该让整段回答降级成"我需要核实"。
    """
    if not citations:
        return GuardResult(ok=True, support_rate=1.0, total_claims=0, cited_claims=0, skipped=True)
    return check(answer, citations)


def check_citations(answer: str, chunks: list[Any]) -> tuple[bool, list[str]]:
    """兼容旧签名（技术方案里写的是这个）。"""
    result = check(answer, chunks)
    return result.ok, result.unsupported


if __name__ == "__main__":
    cites = [{"index": 1, "chunk_id": "a", "title": "退货政策 > 耳机", "score": 9.9}]
    cases = [
        ("耳机拆封后 15 天内可退[1]。", "应通过：有引用且编号合法"),
        ("耳机拆封后 15 天内可退。", "应不通过：断言了事实但没引用"),
        ("可以退[3]。", "应不通过：引用了不存在的编号"),
        ("好的，我帮您查一下。", "应通过：客套话不算断言"),
    ]
    for text, expect in cases:
        r = check(text, cites)
        print(f"ok={r.ok!s:5} rate={r.support_rate:.2f} claims={r.total_claims} bad={r.bad_refs} | {expect}")
        if r.unsupported:
            print("    unsupported:", r.unsupported)
