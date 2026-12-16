"""转人工判定：五个可编号、可统计的条件。

为什么要有编号（面试会问）：
只写 escalated=True，你永远不知道"为什么"转人工，也就无法统计、无法优化。
有了 E1–E5 之后可以跑：
    select reason, count(*) from tickets group by reason order by 2 desc;
→ "E3 占 47%，所以把金额阈值从 500 提到 800"，这才叫有数据支撑的判断。

设计约束：
1. 纯函数，不碰数据库。要查金额就由调用方把 order_amount 传进来——这样能单测。
2. 判定顺序 E5 → E2 → E1 → E3 → E4（法务风险最先、用户明确要求其次），
   但编号不跟着变，因为编号是给统计用的，顺序是给逻辑用的。
3. 返回第一个命中的条件，reason 只记一个（多个原因里最严重的那个）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.config import settings

# E3：从用户话里抽金额（"8999 元" "500块" "¥1,299"）
_AMOUNT_RE = re.compile(r"(\d{2,6}(?:,\d{3})*|\d{3,6})\s*(?:元|块)")

# E5：法务/舆情风险词
# 短确认/短否定词：脱离上文无法分类，但不代表"无法理解"
_CONFIRM_WORDS = {
    "可以", "可以啊", "好的", "好啊", "好", "行", "行吧", "嗯", "嗯嗯",
    "对", "对的", "是", "是的", "要", "需要", "不用", "算了", "不行", "不可以",
    "ok", "OK", "好嘞", "麻烦你了", "谢谢",
}

SENSITIVE_WORDS = (
    "起诉", "律师", "法院", "工商", "12315", "消费者协会", "曝光",
    "媒体", "记者", "差评", "举报", "报警", "赔偿损失",
)

# E4：判断"上一轮是不是没解决"的话术特征
UNRESOLVED_MARKERS = ("已为您登记", "需要核实", "转人工", "请稍等人工")

# 退款/退货类意图才受金额阈值约束（只查物流金额再大也不该转人工）
REFUND_LABELS = {"refund"}
# 但分类器常把"能退我钱吗"判成 policy_qa（问规则），所以不能只看 label，
# 还要看话里有没有退款诉求——金额阈值不该被分类标签绑架。
REFUND_HINTS = ("退", "退款", "退钱", "退货", "赔偿", "赔我")


@dataclass
class Escalation:
    should: bool
    reason: str = ""          # E1..E5；没触发就是空串
    detail: str = ""          # 给人看的说明，写进工单 summary

    def __bool__(self) -> bool:      # 方便写 if escalation:
        return self.should


def _extract_amount(message: str) -> float | None:
    m = _AMOUNT_RE.search(message.replace(",", ""))
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def _recent_unresolved(history: list[dict] | None) -> int:
    """统计最近几轮里"没解决"的 assistant 回复条数。"""
    if not history:
        return 0
    assistants = [m for m in history if m.get("role") == "assistant"][-3:]
    return sum(1 for m in assistants if any(k in (m.get("content") or "") for k in UNRESOLVED_MARKERS))


def check(
    message: str,
    intent,
    history: list[dict] | None = None,
    order_amount: float | None = None,
) -> Escalation:
    """按 E5 → E2 → E1 → E3 → E4 的顺序判定，返回第一个命中的。"""
    label = getattr(intent, "label", "") if intent else ""
    confidence = getattr(intent, "confidence", 1.0) if intent else 1.0

    # E5 法务/舆情：模型答错就是公关事故，必须有人接
    hit = [w for w in SENSITIVE_WORDS if w in message]
    if hit:
        return Escalation(True, "E5", f"涉及风险词：{'、'.join(hit[:3])}")

    # 短确认回复（"可以""好的""嗯"）：单独看无法分类，但它的意思在上一轮问句里。
    # 实测："可以" 被分成 handoff 0.35 → 命中 E2 → 直接转人工。
    # 放在 E2 之前，因为这个低置信的 handoff 根本不构成"明确要求人工"。
    if len(message.strip()) <= 4 and message.strip() in _CONFIRM_WORDS and history:
        return Escalation(False)

    # E2 用户明确要求升级：说了"人工"，或说了"投诉"
    # 「投诉」算明确要求：用户说出"我要投诉"时，他要的是有人接手，不是一个更详细的答案。
    # 注意：隐式不满（"等了一周了"）不算——那类先安抚，见决定2。
    if label == "handoff" and confidence >= settings.handoff_confidence_threshold:
        return Escalation(True, "E2", "用户明确要求人工")
    if "投诉" in message:
        return Escalation(True, "E2", "用户明确表示投诉，需人工接手")

    # E1 分类器自己没把握
    if confidence < settings.handoff_confidence_threshold:
        return Escalation(True, "E1", f"意图置信度 {confidence:.2f} 低于阈值 {settings.handoff_confidence_threshold}")

    # E3 金额超阈值：只看退款类，且金额来自消息或已查到的订单
    refundish = label in REFUND_LABELS or any(w in message for w in REFUND_HINTS)
    amount = _extract_amount(message)
    if amount is None and order_amount is not None and refundish:
        amount = order_amount
    if amount is not None and refundish and amount > settings.refund_amount_limit:
        return Escalation(True, "E3", f"涉及金额 {amount:.0f} 元，超过 {settings.refund_amount_limit} 元阈值")

    # E4 同一会话连续未解决
    if _recent_unresolved(history) >= 2:
        return Escalation(True, "E4", "最近 3 轮中有 2 轮未解决")

    return Escalation(False)


if __name__ == "__main__":
    from types import SimpleNamespace as NS

    ok = NS(label="order_query", confidence=0.92)
    handoff = NS(label="handoff", confidence=1.0)
    low = NS(label="order_query", confidence=0.4)
    refund = NS(label="refund", confidence=0.9)
    bad_hist = [
        {"role": "user", "content": "还是不行"},
        {"role": "assistant", "content": "这个问题我需要核实后再回复您，已为您登记"},
        {"role": "user", "content": "到底行不行"},
        {"role": "assistant", "content": "已为您登记，请稍等人工客服跟进"},
    ]

    cases = [
        ("我要起诉你们", ok, None, None, "E5"),
        ("转人工", handoff, None, None, "E2"),
        ("嗯", low, None, None, "E1"),
        ("这个 8999 元的能退我钱吗", refund, None, None, "E3"),
        ("还是不行", ok, bad_hist, None, "E4"),
        ("我的耳机到哪了", ok, None, None, ""),
    ]
    for msg, it, hist, amt, expect in cases:
        r = check(msg, it, hist, amt)
        mark = "PASS" if r.reason == expect else "FAIL"
        print(f"{mark} | {msg[:14]:16} reason={r.reason or '(无)':3} 期望={expect or '(无)'} | {r.detail}")
