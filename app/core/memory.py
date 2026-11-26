"""会话记忆 + 超预算压缩摘要。

签名约定（技术方案 §2 模块 #3）：
    append(session_id, msg) -> None
    build(session_id, budget) -> (summary, recent_msgs)

验收标准：
- 累计超 settings.context_budget_tokens(6000) 触发摘要
- 摘要必须四段结构化：诉求 / 已确认信息 / 已执行动作 / 待办
- 落库到 sessions.summary 与 messages 表
"""

from __future__ import annotations


async def append(session_id: str, msg: dict) -> None:
    """Day3 实现：写 messages 表，顺手记 token 数。"""
    raise NotImplementedError("Day3 实现：消息落库")


async def build(session_id: str, budget: int | None = None) -> tuple[str, list[dict]]:
    """Day3 实现：返回 (摘要, 最近若干条原文)，总 token 不超过预算。"""
    raise NotImplementedError("Day3 实现：取上下文 + 必要时压缩")
