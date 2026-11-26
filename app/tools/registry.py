"""工具注册表：注册、取 schema、按名调用。

验收标准（技术方案 §2 模块 #7）：
- 校验失败 -> 返回 {"error": ..., "schema": ...} 让模型重试，最多 2 次
- 未注册的工具名 -> 明确报错，不要静默失败（否则模型会一直幻觉工具名）
"""

from __future__ import annotations

from typing import Any

from app.tools.base import Tool

_TOOLS: dict[str, Tool] = {}


def register(tool: Tool) -> None:
    _TOOLS[tool.name] = tool


def get(name: str) -> Tool | None:
    return _TOOLS.get(name)


def schemas() -> list[dict]:
    return [t.schema() for t in _TOOLS.values()]


def names() -> list[str]:
    return list(_TOOLS)


async def call(name: str, args: dict[str, Any]) -> dict:
    """Day2 实现：参数校验 + 异常兜底 + 计时 + 两次重试策略。"""
    raise NotImplementedError("Day2 实现：工具调度与参数校验")
