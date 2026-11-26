"""统一模型调用层：重试、超时、token/cost 计量、trace。

签名约定（技术方案 §2 模块 #1）：
    chat(messages, tools=None, temperature=0.3, timeout=30) -> LLMResult

验收标准：
- 每次调用都记录 prompt_tokens / completion_tokens / cost_cny / latency_ms
- 失败重试 2 次，指数退避（1s, 2s）
- 所有调用只走这一个入口，禁止业务代码里直接 import openai
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class LLMResult:
    content: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_cny: float = 0.0
    latency_ms: float = 0.0
    raw: Any = None


class LLMClient:
    """Day2 实现内部逻辑；现在只保证接口稳定，别处可以放心先引用。"""

    async def chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        temperature: float = 0.3,
        timeout: float = 30.0,
    ) -> LLMResult:
        raise NotImplementedError("Day2 实现：模型调用 + 重试 + 计量")

    async def ping(self) -> bool:
        """healthz 用：发一个最小请求判断连通性。Day2 实现。"""
        raise NotImplementedError("Day2 实现：连通性探测")


_client: LLMClient | None = None


def get_client() -> LLMClient:
    global _client
    if _client is None:
        _client = LLMClient()
    return _client
