"""Agent 主循环（ReAct）——全项目最重要的 150 行。

签名约定（技术方案 §2 模块 #5、§5）：
    async def run(session_id, user_msg) -> AgentResult

验收标准：
- 最多 settings.max_steps(6) 步
- 步数超限 -> 带已有信息生成答案，并标记 incomplete=True
- 每一步都写 trace（工具名、参数、观察、异常、耗时）
- 工具失败且已重试过 -> 注入提示让模型换策略，禁止重复同一调用
- 命中 escalate_to_human -> 立即返回 escalated=True
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Step:
    step: int
    tool: str
    args: dict[str, Any]
    observation: str
    error: str | None = None
    latency_ms: float = 0.0


@dataclass
class AgentResult:
    session_id: str
    reply: str
    intent: Any = None
    citations: list[dict] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    escalated: bool = False
    incomplete: bool = False
    usage: Any = None
    latency_ms: float = 0.0


async def run(session_id: str, user_msg: str) -> AgentResult:
    """Day2 实现：循环骨架照 §5 抄，但每个分支的取舍自己写注释说明。"""
    raise NotImplementedError("Day2 实现：ReAct 循环")
