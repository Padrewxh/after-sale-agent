"""会话记忆：写消息、取上下文、按会话回放。

接口：
    append(session_id, msg) -> None
    build(session_id, budget) -> (summary, recent_msgs)
    list_messages(session_id, limit) -> dict

当前是最小版：不压缩、不摘要，只取最近 6 条。
超预算压缩（改成结构化摘要）留到 Week2 —— 那时有评测集，能量出"压缩后掉了多少准确率"。

三个容易踩的坑：
1. 不要把 role="tool" 的消息回灌。Function Calling 要求每条 tool 消息带 tool_call_id，
   从库里取出来时这个 id 已经丢了，塞回 messages 会直接 400。
   历史只保留 user / assistant 两种角色。
2. 取"最近 N 条"要 `ORDER BY id DESC LIMIT n` 再反转，不能 `ORDER BY id ASC LIMIT n`
   （那取到的是最老的 N 条）。
3. sessions 表要和 messages 表一起维护：第一次 append 时建 session，之后只加 turn_count。
   用 `INSERT ... ON CONFLICT DO UPDATE` 一条语句搞定，别先查再插（并发下会重复插入）。
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime

from app.config import settings

logger = logging.getLogger(__name__)

HISTORY_LIMIT = 6          # 最小版：只取最近 6 条
CHARS_PER_TOKEN = 1.5


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


async def append(session_id: str, msg: dict) -> None:
    """写一条消息，并同步维护 sessions 表。

    msg 形如 {"role": "user", "content": "...", "intent": "order_query", "confidence": 0.9}
    除 role / content 外，可选的 intent / confidence 会写进对应列。
    """
    role = msg.get("role", "user")
    content = msg.get("content", "")
    now = _now()

    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO messages (session_id, role, content, intent, confidence, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, role, content, msg.get("intent"), msg.get("confidence"), now),
        )
        # 一条语句完成"不存在则建、存在则轮次 +1"：比先 SELECT 再决定写什么原子，
        # 两个请求同时到达时不会重复插入。
        conn.execute(
            "INSERT INTO sessions (session_id, turn_count, created_at, updated_at) "
            "VALUES (?, 1, ?, ?) "
            "ON CONFLICT(session_id) DO UPDATE SET "
            "    turn_count = turn_count + 1, "
            "    updated_at = excluded.updated_at",
            (session_id, now, now),
        )
        conn.commit()
    finally:
        conn.close()


async def list_messages(session_id: str, limit: int = 200) -> dict:
    """返回某会话的完整消息（时间正序），给 GET /api/session 用。

    和 build() 的区别：build() 是为了塞进模型上下文——有条数上限和 token 预算；
    这里是给人/前端看的，要全量、要带时间戳，不做截断（只防爆量）。
    """
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT role, content, intent, confidence, created_at FROM messages "
            "WHERE session_id = ? ORDER BY id ASC LIMIT ?",
            (session_id, limit),
        ).fetchall()
        meta = conn.execute(
            "SELECT turn_count, created_at, updated_at FROM sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
    finally:
        conn.close()

    return {
        "exists": meta is not None,
        "turn_count": meta["turn_count"] if meta else 0,
        "created_at": meta["created_at"] if meta else None,
        "updated_at": meta["updated_at"] if meta else None,
        "messages": [dict(r) for r in rows],
    }


async def build(session_id: str, budget: int | None = None) -> tuple[str, list[dict]]:
    """返回 (摘要, 最近若干条原文)，时间正序。

    budget 目前只用来限制历史总字符数（不做摘要），但签名保留——以后加摘要时不用改调用方。
    摘要目前一律返回空字符串。

    预算不够时丢弃最早的几句、保留最新的：用户当下说的话依赖最近的上下文
    （"那这单能退吗"依赖上一轮的单号），半小时前的开场白对当前回答没价值。
    """
    budget = budget or settings.context_budget_tokens
    max_chars = int(budget * CHARS_PER_TOKEN)

    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT role, content FROM messages "
            "WHERE session_id = ? AND role IN ('user', 'assistant') "
            "ORDER BY id DESC LIMIT ?",
            (session_id, HISTORY_LIMIT),
        ).fetchall()
    finally:
        conn.close()

    history: list[dict] = []
    used = 0
    for row in rows:                       # rows 已经从新到旧
        text = row["content"] or ""
        if history and used + len(text) > max_chars:
            break                          # 预算用完就停，保留的是最新的
        history.append({"role": row["role"], "content": text})
        used += len(text)

    history.reverse()                      # 再翻回时间正序
    return "", history


if __name__ == "__main__":
    # 手动验证用：跑完看输出
    import asyncio

    async def _demo() -> None:
        sid = "s_demo_001"
        await append(sid, {"role": "user", "content": "SO20261102011 到哪了"})
        await append(sid, {"role": "assistant", "content": "已发货，中通 ZTO14033992825"})
        await append(sid, {"role": "user", "content": "那这单能退吗"})
        summary, history = await build(sid)
        print("summary:", repr(summary))
        for m in history:
            print(" ", m)

    asyncio.run(_demo())
