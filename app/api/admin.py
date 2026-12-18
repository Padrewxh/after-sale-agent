"""管理接口：健康检查、客服工单队列与状态流转。

路由：
  GET  /healthz                       存活 + 依赖检查
  GET  /api/admin/tickets             工单队列（默认过滤评测流量）
  POST /api/admin/tickets/{id}/status 工单状态流转：open / processing / resolved
  POST /api/admin/eval/run            在线评测触发（未实现：评测由 eval/run_eval.py 离线执行）
"""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, HTTPException, status

from app.config import settings
from app.core import tickets as tickets_store

router = APIRouter(tags=["admin"])


def _check_db() -> str:
    """只读探测：能连上并查一次就算通，不建表。"""
    try:
        conn = sqlite3.connect(settings.db_path)
        conn.execute("SELECT 1").fetchone()
        conn.close()
    except Exception as exc:  # noqa: BLE001
        return f"error: {exc.__class__.__name__}"
    if not settings.db_path.exists():
        return "missing (先跑 python scripts/init_db.py)"
    return "ok"


@router.get("/healthz")
@router.get("/api/healthz")
async def healthz() -> dict:
    """同时挂根路径和 /api 路径，方便直接访问 /healthz。"""
    return {
        "ok": True,
        "service": settings.app_name,
        "version": settings.version,
        "deps": {
            "db": _check_db(),
            "llm": "configured" if settings.llm_api_key else "not_configured",
            "qdrant": "not_configured",  # 未接向量库：40 篇文档用 BM25 就够
        },
    }


@router.post("/api/admin/eval/run")
async def run_eval() -> dict:
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="在线评测未实现：评测由 eval/run_eval.py 离线执行，口径见 eval/README.md",
    )


@router.get("/api/admin/tickets")
async def list_tickets(
    status: str = "",
    include_eval: bool = False,
    limit: int = 50,
) -> dict:
    """客服工单队列。

    include_eval=False（默认）只返回真实会话的工单——
    评测流量有上百条，混在一起会让队列看起来像没人管的垃圾场。
    """
    rows = tickets_store.list_tickets(
        status_filter=status or None, include_eval=include_eval, limit=limit
    )
    return {"count": len(rows), "tickets": rows}


@router.post("/api/admin/tickets/{ticket_id}/status")
async def set_ticket_status(ticket_id: str, payload: dict) -> dict:
    """改工单状态：open → processing → resolved。"""
    new_status = (payload or {}).get("status", "")
    try:
        updated = tickets_store.update_ticket_status(ticket_id, new_status)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail=f"工单不存在：{ticket_id}")
    return {"ok": True, "ticket": updated}
