"""订单与物流查询（只读）。

三条硬要求（技术方案 §2 模块 #8）：
1. search_order(order_id=None, phone=None)，两个都空 → 返回明确 error
2. 查不到返回 {"ok": True, "data": {"found": False}}，绝不返回空字符串让模型自由发挥
3. description 里必须写"查不到就如实告知，不要编造"——工具的 description 也是提示词

设计判断（面试会问，review 时想清楚）：
- 手机号可能对应多单（数据里 13912345678 就有 3 单）。这里选择**返回全部（最多 5 单）**
  并在 brief 里提示"请让用户确认是哪一单"，而不是只返回最新一单。
  理由：返回最新一单会让用户以为查到了，其实是另一单——错得很自信，比查不到更糟。
- 返回值统一 {"ok", "data", "error", "brief"}：
  brief 是给模型看的摘要（省 token），data 是完整结构（需要时再读）。
"""

from __future__ import annotations

import sqlite3
from typing import Any

from app.config import settings
from app.tools.base import Tool

STATUS_CN = {
    "paid": "待发货",
    "shipped": "已发货",
    "in_transit": "运输中",
    "delivered": "已签收",
    "closed": "已关闭",
}

MAX_ORDERS = 5   # 手机号命中多单时最多返回几条


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _assemble(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    """把一条订单拼成"模型能直接读"的结构。"""
    items = [
        dict(r)
        for r in conn.execute(
            "SELECT sku, title, qty, price FROM order_items WHERE order_id = ?",
            (row["order_id"],),
        )
    ]
    ship = conn.execute(
        "SELECT carrier, tracking_no, last_event, updated_at FROM shipments WHERE order_id = ?",
        (row["order_id"],),
    ).fetchone()

    return {
        "order_id": row["order_id"],
        "status": row["status"],
        "status_cn": STATUS_CN.get(row["status"], row["status"]),
        "amount": row["amount"],
        "created_at": row["created_at"],
        "delivered_at": row["delivered_at"],
        "phone": row["phone"],          # 展示时由接口层脱敏，这里给完整值供核对
        "items": items,
        "shipment": dict(ship) if ship else None,
    }


def _brief(order: dict[str, Any]) -> str:
    parts = [
        f"订单 {order['order_id']}",
        f"状态：{order['status_cn']}",
        f"金额 ¥{order['amount']:.2f}",
    ]
    titles = "、".join(f"{i['title']}×{i['qty']}" for i in order["items"])
    if titles:
        parts.append(f"商品：{titles}")
    if order["shipment"]:
        s = order["shipment"]
        parts.append(f"物流：{s['carrier']} {s['tracking_no']}，最新：{s['last_event']}")
    else:
        parts.append("暂无物流信息")
    return "；".join(parts)


class SearchOrderTool(Tool):
    name = "search_order"
    description = (
        "按订单号或手机号查询订单状态、商品明细、金额、物流。"
        "用户问「我的东西到哪了」「订单什么状态」「怎么还没发货」时使用。"
        "如果用户没说订单号也没说手机号，先向用户索取，不要凭空猜参数。"
        "查不到时如实告知用户没有查到，严禁编造订单号、物流单号或状态。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "order_id": {"type": "string", "description": "订单号，形如 SO20261102011"},
            "phone": {
                "type": "string",
                "description": "下单手机号。可以是完整 11 位，也可以是用户说的后四位（如 5678）",
            },
        },
        "required": [],
    }

    async def run(self, order_id: str | None = None, phone: str | None = None, **_: Any) -> dict:
        order_id = (order_id or "").strip() or None
        phone = (phone or "").strip() or None

        if not order_id and not phone:
            return {
                "ok": False,
                "error": "need order_id or phone：至少提供一个，或先向用户索取",
                "data": None,
                "brief": "缺少查询条件",
            }

        conn = _connect()
        try:
            if order_id:
                rows = conn.execute(
                    "SELECT * FROM orders WHERE order_id = ?", (order_id,)
                ).fetchall()
            elif len(phone) >= 11:
                rows = conn.execute(
                    "SELECT * FROM orders WHERE phone = ? ORDER BY created_at DESC", (phone,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM orders WHERE phone LIKE ? ORDER BY created_at DESC",
                    (f"%{phone}",),
                ).fetchall()

            if not rows:
                return {
                    "ok": True,
                    "data": {"found": False, "query": {"order_id": order_id, "phone": phone}},
                    "error": None,
                    "brief": "未查到匹配的订单。请如实告知用户没有查到，不要编造。",
                }

            orders = [_assemble(conn, r) for r in rows[:MAX_ORDERS]]
        finally:
            conn.close()

        if len(orders) == 1:
            brief = _brief(orders[0])
        elif len(rows) > MAX_ORDERS:
            # 命中过多（典型原因：只给了后四位，且重复度高）→ 别把 50 单全塞给模型
            brief = (
                f"匹配到 {len(rows)} 个订单，只列出最近 {MAX_ORDERS} 个，无法确定是哪一单。"
                f"请让用户提供完整手机号或订单号。"
            )
        else:
            # 加序号：用户下一句常说"第二个""第一单"，没有序号模型对不上
            listing = "；".join(
                f"{i}. {o['order_id']}（{o['status_cn']}，{o.get('created_at', '')[:10]}）"
                for i, o in enumerate(orders, start=1)
            )
            brief = (
                f"共查到 {len(rows)} 个订单：{listing}。"
                f"请按上面的序号列出，并让用户确认是哪一单；"
                f"若用户说「第二个」这类序号，就按序号对应，不要重新问单号。"
            )

        return {
            "ok": True,
            "data": {"found": True, "count": len(rows), "orders": orders},
            "error": None,
            "brief": brief,
        }


class GetLogisticsTool(Tool):
    name = "get_logistics"
    description = (
        "查询最新物流轨迹与更新时间。"
        "已知订单号**或快递单号**都可以（如 ZTO14033992825）；"
        "用户只给了一串快递单号时优先用这个工具，不要去调 search_order。"
        "两者都没有时先向用户索取。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "order_id": {"type": "string", "description": "订单号（SO 开头）或快递单号（如 ZTO 开头）"},
        },
        "required": ["order_id"],
    }

    async def run(self, order_id: str, **_: Any) -> dict:
        conn = _connect()
        try:
            # 订单号和快递单号都试：用户手里常常只有快递单号
            row = conn.execute(
                "SELECT order_id, carrier, tracking_no, last_event, updated_at "
                "FROM shipments WHERE order_id = ? OR tracking_no = ?",
                (order_id, order_id),
            ).fetchone()
        finally:
            conn.close()

        if row is None:
            return {
                "ok": True,
                "data": {"found": False, "order_id": order_id},
                "error": None,
                "brief": f"{order_id} 没有对应的物流记录（可能未发货、已关闭，或单号有误）。",
            }

        data = dict(row)
        return {
            "ok": True,
            "data": {"found": True, "order_id": order_id, **data},
            "error": None,
            "brief": (
                f"{order_id}：{data['carrier']} {data['tracking_no']}，"
                f"最新状态「{data['last_event']}」（更新于 {data['updated_at']}）"
            ),
        }
