"""转人工五条件的单元测试（离线、不花钱）。

守的是"该转的必须转"和"不该转的别烦人"两件事。
后者同样重要：过度转人工会让自动化率虚低，指标上体现为"人工占比过高"。
"""

from __future__ import annotations

from types import SimpleNamespace as NS

import pytest

from app.core.escalate import check

OK = NS(label="order_query", confidence=0.92)
HANDOFF = NS(label="handoff", confidence=1.0)
LOW = NS(label="order_query", confidence=0.4)
REFUND = NS(label="refund", confidence=0.9)
POLICY = NS(label="policy_qa", confidence=0.88)


def test_E5_风险词优先于其他条件():
    # 同时含"转人工"和"起诉"，应该记 E5（法务风险最严重）
    r = check("我要起诉你们，转人工", OK)
    assert r.reason == "E5"


def test_E2_明确要求人工():
    assert check("给我转人工", HANDOFF).reason == "E2"


def test_E1_置信度过低():
    assert check("嗯", LOW).reason == "E1"


def test_E3_金额超阈值():
    assert check("这个 8999 元的能退我钱吗", REFUND).reason == "E3"


def test_E3_不依赖分类标签():
    """分类器常把"能退我钱吗"判成 policy_qa（在问规则），
    金额阈值不该因此失效——否则 8999 元的退款请求会被自动处理。"""
    assert check("这个 8999 元的能退我钱吗", POLICY).reason == "E3"


def test_E3_纯查询大额订单不转人工():
    """只问物流、没有退款诉求时，金额再大也不该转人工。"""
    r = check("我那个 8999 的显示器到哪了", OK, order_amount=8999)
    assert r.should is False


@pytest.mark.parametrize("history", [None, [], [{"role": "user", "content": "在吗"}]])
def test_E4_历史不足时不误判(history):
    r = check("还是不行", OK, history=history)
    assert r.should is False


def test_E4_连续两轮未解决():
    history = [
        {"role": "user", "content": "还是不行"},
        {"role": "assistant", "content": "这个问题我需要核实后再回复您，已为您登记"},
        {"role": "user", "content": "到底行不行"},
        {"role": "assistant", "content": "已为您登记，请稍等人工客服跟进"},
    ]
    assert check("那怎么办", OK, history=history).reason == "E4"


def test_正常问题不转人工():
    r = check("我的耳机到哪了", OK)
    assert r.should is False
    assert r.reason == ""


def test_显式投诉算明确要求升级():
    """用户说出"投诉"时，他要的是有人接手，不是一个更详细的答案。"""
    assert check("我要投诉你们的快递员", NS(label="complaint", confidence=0.9)).reason == "E2"


def test_隐式不满不转人工():
    """按决定2：隐式抱怨先安抚，别把自动化率做崩。"""
    r = check("等了一周了，一点动静都没有", NS(label="order_query", confidence=0.9))
    assert r.should is False


# ── 实体强规则（router）────────────────────────────────────
import pytest as _pytest


@_pytest.mark.asyncio
async def test_含实体按查单处理_不看置信度():
    """有订单号/手机尾号/物流单号时，一定是查单。

    实测："我手机尾号 1010 的订单" 模型只给 0.50 置信度，低于阈值 0.6 被 E1 转人工，
    用户明明给了线索却被告知"没能理解"。有实体的查询用规则兜底更可靠。
    """
    from app.core.router import classify

    for q in ("我手机尾号 1010 的订单", "手机尾号1010", "SO20261102011 到哪了"):
        r = await classify(q)
        assert r.label == "order_query", f"{q} 被判成 {r.label}"
        assert r.confidence >= 0.9


@_pytest.mark.asyncio
async def test_没有实体时仍走模型():
    from app.core.router import classify

    r = await classify("这个耳机多少钱")
    assert r.label == "chitchat"


def test_短确认回复不触发E1():
    """'可以'单独看无法分类（handoff 0.35），但它是在回答上一轮的问句。

    有上文时不该因为低置信就转人工——那会把"可以/好的/嗯"这种最高频回复全推进人工队列。
    """
    from app.core.escalate import check as esc

    hist = [
        {"role": "user", "content": "SO20261102011 现在什么状态"},
        {"role": "assistant", "content": "需要我再帮您查物流详情吗？"},
    ]
    r = esc("可以", NS(label="handoff", confidence=0.35), history=hist)
    assert r.should is False


def test_没有上文的短确认仍然转人工():
    """第一句话就是'可以'——真的没法理解，该转。"""
    from app.core.escalate import check as esc

    r = esc("可以", NS(label="handoff", confidence=0.35), history=[])
    assert r.should is True and r.reason == "E1"
