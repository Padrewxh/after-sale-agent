"""建退款工单（写操作，风险最高）。

验收标准（技术方案 §2 模块 #9）：
- 必须 confirmed=True 才真的写库；模型单方面决定不算确认
- idempotency_key 防重复建单：同一意图重复调用只能落一张单
- 金额 > settings.refund_amount_limit(500) 强制转人工，不允许自动建单
"""

from __future__ import annotations

from app.tools.base import Tool


class CreateRefundTicketTool(Tool):
    name = "create_refund_ticket"
    description = (
        "为用户创建退款工单。仅在用户明确要求退款、且已确认订单号与金额后调用。"
        "金额超过 500 元不要调用本工具，改用 escalate_to_human。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "order_id": {"type": "string"},
            "reason": {"type": "string", "description": "退款原因，来自用户原话"},
            "amount": {"type": "number"},
            "idempotency_key": {
                "type": "string",
                "description": "幂等键，建议 session_id + order_id + 意图哈希",
            },
            "confirmed": {"type": "boolean", "description": "用户是否已明确确认"},
        },
        "required": ["order_id", "reason", "amount", "idempotency_key", "confirmed"],
    }

    async def run(self, **kwargs) -> dict:
        raise NotImplementedError("Day4 实现：写 tickets 表 + 幂等 + 金额闸门")
