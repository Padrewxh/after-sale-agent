"""统一模型调用层：重试、超时、token/cost 计量、trace。

签名约定（技术方案 §2 模块 #1）：
    chat(messages, tools=None, temperature=0.3, timeout=30) -> LLMResult

验收标准：
- 每次调用都记录 prompt_tokens / completion_tokens / cost_cny / latency_ms
- 失败重试 2 次，指数退避（1s, 2s）
- 所有调用只走这一个入口，禁止业务代码里直接 import openai

═══ 分工 ═══
传输层（发 HTTP 请求）我已经写好了，那是 boilerplate，不值得你花时间。
剩下 5 处【你填】是判断，不是打字：
  1 max_tokens 给多少           → 你已经被它坑过一次（半截 JSON）
  2 怎么从响应里取内容           → tool_calls 可能是 None
  3 token 怎么算成钱            → 面试 A7
  4 日志要记什么                → 明天的你看得懂吗
  5 重试怎么做、哪些错误不该重试  → 面试 A3
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """模型调用失败（重试完还失败、或不可重试的错误）。带 status_code 方便上层分流。"""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass
class LLMResult:
    content: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_cny: float = 0.0
    latency_ms: float = 0.0
    attempts: int = 1      # 实际尝试了几次（面试问"重试有没有生效"就靠它）
    raw: Any = None


class LLMClient:
    def __init__(self) -> None:
        self.base_url = settings.llm_base_url.rstrip("/")
        self.model = settings.llm_model
        self.api_key = settings.llm_api_key
        self.price_in = settings.llm_price_in_per_1k
        self.price_out = settings.llm_price_out_per_1k
        self.url = f"{self.base_url}/chat/completions"

    async def chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        temperature: float = 0.3,
        timeout: float | None = None,
    ) -> LLMResult:
        timeout = timeout or settings.llm_timeout_s

        # ══【你填 1】输出上限 ═══════════════════════════════════
        # 线索：你的模型是推理型，思考 token 也算在里面（实测 160/167 是思考）。
        # 太大：模型可能絮叨、响应变慢；太小：JSON 被截断（你已经见过一次）。
        # 填一个整数，并想清楚为什么是这个数。
        max_tokens = 1024
        #max_tokens 是上限，不是预扣。设 1024 只生成 250 个 token，就只按 250 收钱。所以“给大一点会变贵”是误解——真正的成本由实际输出决定。
        # 截断是正确性 bug，成本只是钱。你宁可多花 0.001 元，也不要让评测里出现“模型答非所问”，因为后者会污染你的准确率数字，而准确率是你简历上唯一的硬指标。
        # 留 2 倍余量应对多轮。上面测的是单轮；接了记忆之后，输入里带历史，模型思考会更长。509 × 2 ≈ 1024。
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            # OpenAI function calling 的标准格式，D3 才会用到。现在知道有这回事就行。
            payload["tools"] = tools

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        started = time.perf_counter()

        # ── 传输层：这段是我写的 boilerplate，不用改 ──────────────
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(self.url, headers=headers, json=payload)

        latency_ms = (time.perf_counter() - started) * 1000

        if resp.status_code != 200:
            # 先用最直白的处理跑通；【你填 5】再决定哪些错误该重试
            raise LLMError(
                f"HTTP {resp.status_code}: {resp.text[:300]}", resp.status_code
            )

        data = resp.json()

        # ══【你填 2】解析 ═══════════════════════════════════════
        # 结构（想确认就 print 一下）：
        #   data["choices"][0]["message"]["content"]        → 文本，可能是 None
        #   data["choices"][0]["message"].get("tool_calls") → 可能是 None，不是 []
        # 要求：没内容时 content 给 ""，tool_calls 给 []。别让 None 流到下游。
        content = ...
        tool_calls = ...

        # ══【你填 3】计量与成本 ═════════════════════════════════
        # data["usage"] 里有 prompt_tokens / completion_tokens
        # cost = prompt_tokens/1000*self.price_in + completion_tokens/1000*self.price_out
        # 单价是"元/千 token"，按"元/百万"算会差 1000 倍。
        prompt_tokens = 0
        completion_tokens = 0
        cost_cny = 0.0

        result = LLMResult(
            content=content,
            tool_calls=tool_calls,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_cny=cost_cny,
            latency_ms=latency_ms,
            attempts=1,
            raw=data,
        )

        # ══【你填 4】一行结构化日志 ═════════════════════════════
        # 要求：只看这一行就能回答"花多少、多快、几次尝试"。
        # 用 logger.info("...%s...", 值) 的占位符写法，别用 f-string。
        pass

        return result

    async def ping(self) -> bool:
        """healthz 用：发最小请求判断连通性。别抛异常，失败返回 False。"""
        try:
            result = await self.chat(
                [{"role": "user", "content": "回复一个字：好"}],
                timeout=5.0,
            )
            return bool(result.content)
        except Exception:  # noqa: BLE001 - 探测接口不该把异常抛给 healthz
            return False


_client: LLMClient | None = None


def get_client() -> LLMClient:
    global _client
    if _client is None:
        _client = LLMClient()
    return _client


async def chat(
    messages: list[dict],
    tools: list[dict] | None = None,
    temperature: float = 0.3,
    timeout: float | None = None,
) -> LLMResult:
    """模块级快捷入口，业务代码统一用这个（不用自己管实例）。

    注意：这里只做转发，重试和计量都在 LLMClient.chat 里，别在这里重复实现。
    """
    return await get_client().chat(
        messages, tools=tools, temperature=temperature, timeout=timeout
    )
