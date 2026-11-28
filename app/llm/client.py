"""统一模型调用层：重试、超时、token/cost 计量、trace。

签名约定（技术方案 §2 模块 #1）：
    chat(messages, tools=None, temperature=0.3, timeout=30) -> LLMResult

验收标准：
- 每次调用都记录 prompt_tokens / completion_tokens / cost_cny / latency_ms
- 失败重试 2 次，指数退避（1s, 2s）
- 所有调用只走这一个入口，禁止业务代码里直接 import openai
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
    reasoning_content: str = ""   # 推理型模型（deepseek-flash/reasoner）的思考内容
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

        # max_tokens 是上限，不是预扣：设 1024 只生成 250 个 token 就只按 250 收钱。
        # 所以"给大一点会更贵"是误解，成本由实际输出决定。
        # 截断是正确性 bug，成本只是钱：宁可多花 0.001 元，也别让评测里出现答非所问。
        # 实测单轮最长 509（含 409 思考 token），留 2 倍余量应对接记忆后的多轮。
#01
        max_tokens = 1024

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            # OpenAI function calling 标准格式，D3 才用得上。
            payload["tools"] = tools

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        started = time.perf_counter()
        max_attempts = settings.llm_max_retries + 1     # 首次 1 次 + 重试 2 次
        resp: httpx.Response | None = None
        last_error: Exception | None = None

        # ══════════ 重试循环：这段由你写（5 步）══════════════════
        # 已给：循环次数 max_attempts、记录变量 resp / last_error、结尾的 for-else 兜底。
        # 要写：循环体内部。按下面 5 步填，写完把 raise NotImplementedError 删掉。
        #
        # 第 1 步｜发请求
        #   async with httpx.AsyncClient(timeout=timeout) as client:
        #       resp = await client.post(self.url, headers=headers, json=payload)
        #
        # 第 2 步｜把"网络层异常"和"HTTP 状态码"分开处理
        #   网络异常（超时、连不上）不会给你状态码，它会抛异常，必须用 try/except 抓住。
        #   抓住之后：把异常存进 last_error，然后继续下一轮（这类错误值得重试）。
        #
        # 第 3 步｜拿到响应后分三种
        #   200        → break，跳出循环去解析
        #   429 / 5xx  → 可重试：存 last_error，继续下一轮
        #   其他 4xx   → 立刻 raise（想清楚：为什么它不该重试？重试能修好它吗？）
        #
        # 第 4 步｜该重试时等多久
        #   要求：第 1 次重试等 1 秒，第 2 次等 2 秒。
        #   提示：await asyncio.sleep(...)，用 attempt 算出秒数（2 的多少次方）。
        #   想清楚：为什么不是每次都等 1 秒？
        #
        # 第 5 步｜别忘了它是"最后一次尝试"
        #   最后一次失败时不该再 sleep（等完也没下一次了），直接让循环结束，
        #   由下面的 for-else 统一抛错。
        for attempt in range(1, max_attempts + 1):
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    resp = await client.post(self.url, headers=headers, json=payload)
            except httpx.HTTPError as exc:
                # 网络层错误：超时、连不上、DNS 失败。没有状态码，只能靠重试
                last_error = exc
                logger.warning(
                    "llm 网络异常 attempt=%d/%d type=%s",
                    attempt, max_attempts, exc.__class__.__name__,
                )
            else:
                if resp.status_code == 200:
                    break
                last_error = LLMError(
                    f"HTTP {resp.status_code}: {resp.text[:300]}", resp.status_code
                )
                if resp.status_code != 429 and resp.status_code < 500:
                    raise last_error  # 4xx（除 429）：我们的问题，重试也修不好
                logger.warning(
                    "llm 可重试错误 attempt=%d/%d status=%d",
                    attempt, max_attempts, resp.status_code,
                )

            if attempt < max_attempts:
                await asyncio.sleep(2 ** (attempt - 1))

        else:
            # for-else：循环正常跑完（没 break）说明所有尝试都失败了
            raise LLMError(f"重试 {max_attempts} 次仍失败：{last_error}") from last_error

        latency_ms = (time.perf_counter() - started) * 1000
        data = resp.json()
#02
        # ── 解析 ──────────────────────────────────────────────
        # 三个 or 兜底分别防三件事：
        #   choices 为空（被内容过滤/服务端异常）→ 别让 [0] 抛 IndexError
        #   content 是 None（模型只返回了 tool_calls）→ 统一成 ""
        #   tool_calls 是 None（正常文本回答）→ 统一成 []，下游直接 for 循环不会炸
        message = (data.get("choices") or [{}])[0].get("message") or {}
        content = message.get("content") or ""
        tool_calls = message.get("tool_calls") or []
        # 推理型模型会返回这个字段；多轮工具调用时必须原样回传，否则接口报 400
        reasoning_content = message.get("reasoning_content") or ""
#03
        # ── 计量与成本 ────────────────────────────────────────
        # 单价是"元/千 token"，所以除以 1000；按百万算会差 1000 倍。
        # completion_tokens 已包含推理模型的思考 token，所以思考是按输出价付钱的。
        usage = data.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)
        cost_cny = (
            prompt_tokens / 1000 * self.price_in
            + completion_tokens / 1000 * self.price_out
        )

        result = LLMResult(
            content=content,
            tool_calls=tool_calls,
            reasoning_content=reasoning_content,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_cny=cost_cny,
            latency_ms=latency_ms,
            attempts=attempt,
            raw=data,
        )
#04
        # ── 一条日志回答三个问题 ──────────────────────────────
        # 花多少（cost）、多快（latency）、有没有重试（attempts）。
        # 用 %s 占位符而不是 f-string：日志级别没开时不会做字符串拼接。
        logger.info(
            "llm | model=%s tokens=%d+%d cost=%.6f latency=%.0fms attempts=%d",
            self.model, prompt_tokens, completion_tokens,
            cost_cny, latency_ms, attempt,
        )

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
