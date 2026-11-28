"""router 的解析测试：全部不花钱、不联网。

为什么这些测试比那 14 条评测更重要：
14 条评测测的是"模型分类对不对"（要花钱、结果会变）；
这里测的是"模型输出脏了，代码会不会崩"（不花钱、结果永远确定）。
线上事故多数来自后者——因为前者你能看见，后者只在大半夜出现。
"""

from __future__ import annotations

import pytest

from app.core.router import Intent, _parse, classify


def test_正常输出():
    intent = _parse('{"label": "order_query", "confidence": 0.9, "slots": {"order_id": "SO1"}}')
    assert intent.label == "order_query"
    assert intent.confidence == 0.9
    assert intent.slots["order_id"] == "SO1"


def test_markdown围栏():
    raw = '```json\n{"label": "refund", "confidence": 0.8, "slots": {}}\n```'
    assert _parse(raw).label == "refund"


def test_前面带废话():
    raw = '好的，分类如下：\n{"label": "policy_qa", "confidence": 0.7, "slots": {}}'
    assert _parse(raw).label == "policy_qa"


def test_后面跟解释():
    raw = '{"label": "chitchat", "confidence": 0.9, "slots": {}}\n如需进一步帮助请告诉我。'
    assert _parse(raw).label == "chitchat"


def test_输出被截断():
    """max_tokens 不够时会发生，兜底必须是 handoff 而不是抛异常。"""
    intent = _parse('{"label": "ord')
    assert intent.label == "handoff"
    assert intent.confidence == 0.0


def test_中文标签():
    """模型偶尔不听枚举约束。给中文标签时不能当正常结果用。"""
    intent = _parse('{"label": "物流查询", "confidence": 0.9}')
    assert intent.label == "handoff"
    assert intent.confidence == 0.0


def test_空输出():
    assert _parse("").label == "handoff"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('{"label": "refund", "confidence": "0.9"}', 0.9),    # 字符串数字
        ('{"label": "refund", "confidence": 1.5}', 1.0),      # 越界上限
        ('{"label": "refund", "confidence": -0.2}', 0.0),     # 越界下限
        ('{"label": "refund"}', 0.0),                         # 缺字段
        ('{"label": "refund", "confidence": "高"}', 0.0),     # 无法转数字
    ],
)
def test_置信度异常值(raw: str, expected: float):
    assert _parse(raw).confidence == pytest.approx(expected)


def test_slots不是对象():
    intent = _parse('{"label": "refund", "confidence": 0.9, "slots": "无"}')
    assert intent.slots == {}


@pytest.mark.asyncio
async def test_规则短路不调模型():
    """强规则命中时不该有任何网络请求，所以必然在毫秒级返回。"""
    import time

    started = time.perf_counter()
    intent = await classify("给我转人工")
    elapsed = time.perf_counter() - started

    assert isinstance(intent, Intent)
    assert intent.label == "handoff"
    assert intent.confidence == 1.0
    assert elapsed < 0.05, f"耗时 {elapsed:.3f}s，说明规则没短路、去调模型了"


@pytest.mark.asyncio
async def test_投诉规则短路():
    intent = await classify("我要投诉你们")
    assert intent.label == "complaint"
    assert intent.confidence == 1.0
