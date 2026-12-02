"""工单落库（目前只有转人工一种）。

为什么必须幂等：
用户连点两次发送、前端超时重试、或我们自己的重试逻辑，都可能让同一个会话
在同一步触发两次转人工。没有幂等键就会建出两张工单，客服接到两份重复单。

做法：idempotency_key 唯一 + INSERT ... ON CONFLICT DO NOTHING。
注意 idempotency_key 里必须包含"第几轮"，否则同一会话同一个 reason 第二次真的需要
转人工时会被挡掉——那就变成"该建的工单没建"，比重复更糟。
"""

from __future__ import annotations

import logging
import sqlite3
import uuid
from datetime import datetime

from app.config import settings

logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def create_handoff_ticket(
    session_id: str,
    reason: str,
    summary: str,
    turn: int,
    order_id: str | None = None,
    amount: float | None = None,
) -> str | None:
    """建一张转人工工单。重复调用返回已存在的那张的 id（或 None 表示被去重）。

    返回 ticket_id 便于日志追踪；被去重时返回 None。
    """
    ticket_id = f"T{uuid.uuid4().hex[:10]}"
    key = f"{session_id}:handoff:{reason}:{turn}"

    conn = sqlite3.connect(settings.db_path)
    try:
        cur = conn.execute(
            "INSERT INTO tickets "
            "(ticket_id, order_id, session_id, type, reason, summary, amount, status, created_at, idempotency_key) "
            "VALUES (?, ?, ?, 'handoff', ?, ?, ?, 'open', ?, ?) "
            "ON CONFLICT(idempotency_key) DO NOTHING",
            (ticket_id, order_id, session_id, reason, summary[:500], amount, _now(), key),
        )
        conn.commit()
        created = cur.rowcount > 0
    finally:
        conn.close()

    if not created:
        logger.info("工单已存在，跳过 ticket_key=%s", key)
        return None

    logger.info("建工单 ticket=%s session=%s reason=%s", ticket_id, session_id, reason)
    return ticket_id
