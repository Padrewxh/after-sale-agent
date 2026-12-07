"""会话记忆：写消息、取上下文。

签名约定（技术方案 §2 模块 #3）：
    append(session_id, msg) -> None
    build(session_id, budget) -> (summary, recent_msgs)

今天只做最小版：**不压缩、不摘要**，只取最近 6 条。
超预算压缩（改成结构化摘要）留到 Week2 —— 那时你有评测集，能量出"压缩后掉了多少准确率"。

对框架的三处判断，你自己写（下面标了【填空 N】）。

三个容易踩的坑：
1. **不要把 role="tool" 的消息回灌**。Function Calling 要求每条 tool 消息带 tool_call_id，
   你从库里取出来时这个 id 已经丢了，塞回 messages 会直接 400。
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
from typing import Any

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

    """写一条消息，并同步维护 sessions 表。

    msg 形如 {"role": "user", "content": "...", "intent": "order_query", ...}
    除了 role / content，其余键如果有，就写进对应的列（intent / confidence / tool_name ...）。
    """
    # ══════════════════════════════════════════════════════
    # 【填空 1】两件事：
    #   a) INSERT INTO messages (session_id, role, content, intent, confidence, created_at)
    #      —— 注意：session 不存在时直接插 messages 也行（schema 里 messages.session_id 没有外键约束）
    #   b) INSERT INTO sessions (session_id, user_id, turn_count, created_at, updated_at)
    #      VALUES (...)
    #      ON CONFLICT(session_id) DO UPDATE SET
    #          turn_count = turn_count + 1,
    #          updated_at = excluded.updated_at
    # 想清楚：为什么用 ON CONFLICT 而不是"先 SELECT 再决定 INSERT 还是 UPDATE"？
    # ══════════════════════════════════════════════════════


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
    """返回 (摘要, 最近若干条原文)。
    budget 今天用不上（不做压缩），但签名里保留——Week2 加摘要时不用改调用方。
    摘要今天一律返回空字符串。
    """
    # ══════════════════════════════════════════════════════
    # 【填空 2】三步：
    #   a) SELECT role, content FROM messages
    #      WHERE session_id = ? AND role IN ('user','assistant')
    #      ORDER BY id DESC LIMIT ?
    #   b) 结果反转（因为上面是倒序取的，要还原成时间正序）
    #   c) 转成 [{"role": ..., "content": ...}]
    #
    # 可选（推荐做）：按字符数截断，别让历史把上下文吃穿。
    #   从最新的往回累加，字符数超过 budget*CHARS_PER_TOKEN 就停。
    #   想清楚：为什么应该"从最新的往回留"，而不是"从最早的往后留"？
    # ══════════════════════════════════════════════════════
    raise NotImplementedError("填空 2：取最近 N 条历史")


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
