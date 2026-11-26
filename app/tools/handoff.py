"""转人工。

验收标准（技术方案 §2 模块 #10）：
- escalate(reason, context_summary) -> 工单号 + 预计等待
- 必须把上下文摘要写进 tickets 表，否则人工接手等于从零开始
"""

from __future__ import annotations

from app.tools.base import Tool


class EscalateTool(Tool):
    name = "escalate_to_human"
    description = (
        "转接人工客服。用户明确要求人工、情绪激烈投诉、或问题超出权限时使用。"
        "调用后本轮对话立即结束，不要再调用其他工具。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "reason": {"type": "string", "description": "转人工原因，一句话"},
            "context_summary": {
                "type": "string",
                "description": "给人工看的上下文：用户诉求、已确认信息、已执行动作",
            },
        },
        "required": ["reason", "context_summary"],
    }

    async def run(self, **kwargs) -> dict:
        raise NotImplementedError("Day4 实现：写 tickets(type=handoff) 并返回工单号")
