"""订单与物流查询（只读）。

验收标准（技术方案 §2 模块 #8）：
- search_order(order_id=None, phone=None)
- 查不到必须返回明确的 not_found，绝不能让模型自由发挥编一个订单号
"""

from __future__ import annotations

from app.tools.base import Tool


class SearchOrderTool(Tool):
    name = "search_order"
    description = (
        "按订单号或手机号查询订单状态、商品明细、金额。"
        "用户问「我的东西到哪了」「订单什么状态」时使用。"
        "不要用于查询政策规则；不要在没有订单号/手机号时瞎猜参数。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "order_id": {"type": "string", "description": "订单号，形如 SO20261205001"},
            "phone": {"type": "string", "description": "下单手机号，与 order_id 二选一"},
        },
    }

    async def run(self, **kwargs) -> dict:
        raise NotImplementedError("Day2 实现：查 orders / order_items / shipments")


class GetLogisticsTool(Tool):
    name = "get_logistics"
    description = "查询某个订单的最新物流轨迹与预计送达时间。已知订单号时使用。"
    parameters = {
        "type": "object",
        "properties": {"order_id": {"type": "string"}},
        "required": ["order_id"],
    }

    async def run(self, **kwargs) -> dict:
        raise NotImplementedError("Day2 实现：查 shipments 表")
