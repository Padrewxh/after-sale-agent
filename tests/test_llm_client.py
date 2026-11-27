"""LLM 客户端的验收测试（跑一次真请求，约几厘钱）。

跑法：
    .venv/Scripts/python -m pytest tests/test_llm_client.py -q

它现在是红的（NotImplementedError），你写完 chat() 之后变绿——这就是"红→绿"。
"""

from __future__ import annotations

import pytest

from app.config import settings
from app.llm.client import LLMError, chat

pytestmark = pytest.mark.skipif(
    not settings.llm_api_key or settings.llm_api_key.startswith("sk-xxxx"),
    reason="需要 .env 里填真实 LLM_API_KEY",
)


@pytest.mark.asyncio
async def test_chat_returns_content_and_metrics():
    result = await chat([{"role": "user", "content": "只回复两个字：收到"}])

    assert result.content, "content 不该为空"
    assert result.prompt_tokens > 0, "没拿到 usage.prompt_tokens"
    assert result.completion_tokens > 0, "没拿到 usage.completion_tokens"
    assert result.latency_ms > 0, "没记耗时"
    assert result.attempts >= 1


@pytest.mark.asyncio
async def test_cost_matches_token_math():
    """成本必须是算出来的，不是拍的：两项单价都为 0 时应该刚好 0。"""
    result = await chat([{"role": "user", "content": "回复：1"}])

    expected = (
        result.prompt_tokens / 1000 * settings.llm_price_in_per_1k
        + result.completion_tokens / 1000 * settings.llm_price_out_per_1k
    )
    assert result.cost_cny == pytest.approx(expected, rel=1e-6), (
        "成本公式对不上：检查是不是只算了输入，或漏了 /1000"
    )


@pytest.mark.asyncio
async def test_bad_key_raises_not_retries():
    """401 属于"重试也没用"的错误：必须立刻抛，累计等待要小于 2 秒。

    如果这里超时了，说明你把 401 也当成了可重试错误，白等 1s + 2s 才报错。
    """
    import time

    from app.llm.client import LLMClient

    bad = LLMClient()
    bad.api_key = "sk-invalid-key-for-test"
    started = time.perf_counter()
    with pytest.raises(LLMError):
        await bad.chat([{"role": "user", "content": "hi"}], timeout=10.0)
    assert time.perf_counter() - started < 2.0, "401 不该重试，检查你的重试条件"


@pytest.mark.asyncio
async def test_retries_on_500_then_succeeds(monkeypatch):
    """模拟服务端连续两次 500、第三次 200：验证重试真的发生，attempts 记录真实次数。

    这条是"重试有没有写对"的靶子。它用假的 post 替换真请求，不花钱、不用网。
    """
    import httpx

    from app.llm.client import LLMClient

    calls = {"n": 0}

    async def fake_post(self, url, **kwargs):  # noqa: ANN001, ANN002
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(500, text='{"error":"boom"}')
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    result = await LLMClient().chat([{"role": "user", "content": "hi"}])

    assert calls["n"] == 3, f"应该请求 3 次，实际 {calls['n']} 次（可能没重试，或重试太多）"
    assert result.attempts == 3, "attempts 要记录真实尝试次数，不能写死 1"
    assert result.content == "ok"
