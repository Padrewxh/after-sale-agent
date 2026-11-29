"""工具注册表：注册、取 schema、按名调用。

验收标准（技术方案 §2 模块 #7）：
- 校验失败 -> 返回 {"error": ..., "schema": ...} 让模型重试
- 未注册的工具名 -> 明确报错，不要静默失败（否则模型会一直幻觉工具名）

核心设计（面试必问）：
**工具出错时返回错误，而不是抛异常。**
因为错误信息是给"模型"看的——它看到 "缺少必填参数 order_id" 后会自己补参数再试；
如果抛异常，异常只会飞到 API 层变成 500，模型永远不知道发生了什么，只能瞎猜。
唯一该抛的是"程序 bug"，而参数错、超时、查不到都属于"业务上正常的失败"。
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from app.tools.base import Tool
from app.tools.order import GetLogisticsTool, SearchOrderTool
from app.tools.policy import SearchPolicyTool

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_S = 5.0

_TOOLS: dict[str, Tool] = {}


def register(tool: Tool) -> None:
    _TOOLS[tool.name] = tool


def get(name: str) -> Tool | None:
    return _TOOLS.get(name)


def schemas() -> list[dict]:
    return [t.schema() for t in _TOOLS.values()]


def names() -> list[str]:
    return list(_TOOLS)


def _validate(tool: Tool, args: dict[str, Any]) -> str | None:
    """最简校验：必填、未知键、字符串类型。返回错误描述或 None。

    为什么不用 Pydantic：工具 schema 是 JSON Schema，本来就够用；
    这里只要能给模型一句"人话"的错误，不必引入第二套校验体系。
    """
    props: dict[str, Any] = tool.parameters.get("properties", {})

    for key in tool.parameters.get("required", []):
        if key not in args or args[key] in (None, ""):
            return f"缺少必填参数 {key}；可用参数：{list(props)}"

    for key, value in args.items():
        if key not in props:
            return f"未知参数 {key}；可用参数：{list(props)}"
        if props[key].get("type") == "string" and not isinstance(value, str):
            return f"参数 {key} 应为字符串，实际是 {type(value).__name__}"

    return None


async def call(name: str, args: dict[str, Any] | None = None, timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
    """按名调用工具。任何失败都返回 dict，不抛异常。"""
    tool = get(name)
    if tool is None:
        # 明确报错 + 给出可用工具名，避免模型反复幻觉工具名
        return {
            "ok": False,
            "error": f"unknown_tool: {name}；可用工具：{names()}",
            "data": None,
            "brief": "工具不存在",
        }

    args = args or {}
    error = _validate(tool, args)
    if error:
        logger.warning("tool 参数校验失败 name=%s err=%s args=%s", name, error, args)
        return {
            "ok": False,
            "error": error,
            "schema": tool.parameters,   # 把 schema 一起回给模型，它才知道怎么改
            "data": None,
            "brief": f"参数不合法：{error}",
        }

    started = time.perf_counter()
    try:
        result = await asyncio.wait_for(tool.run(**args), timeout=timeout_s)
    except asyncio.TimeoutError:
        logger.warning("tool 超时 name=%s timeout=%ss", name, timeout_s)
        return {
            "ok": False,
            "error": f"timeout: 工具 {name} 执行超过 {timeout_s}s，请换一种方式或告知用户稍后再试",
            "data": None,
            "brief": "工具执行超时",
        }
    except Exception as exc:  # noqa: BLE001 - 工具内部的 bug 不该打挂整个会话
        logger.exception("tool 执行异常 name=%s", name)
        return {
            "ok": False,
            "error": f"{exc.__class__.__name__}: {exc}",
            "data": None,
            "brief": "工具执行出错",
        }

    latency_ms = (time.perf_counter() - started) * 1000
    result.setdefault("latency_ms", round(latency_ms, 1))
    logger.info(
        "tool name=%s ok=%s %.1fms brief=%s",
        name, result.get("ok"), latency_ms, str(result.get("brief"))[:60],
    )
    return result


# 注册内置工具（放在文件末尾，避免和 import 顺序打架）
register(SearchOrderTool())
register(GetLogisticsTool())
register(SearchPolicyTool())
