"""管理接口：健康检查、评测触发。

对应技术方案 §3.1：
  GET  /api/healthz          存活 + 依赖检查
  POST /api/admin/eval/run   跑评测（Day8 实现）
"""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, HTTPException, status

from app.config import settings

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
    """同时挂根路径和 /api 路径，方便 TODAY.md 里直接访问 /healthz。"""
    return {
        "ok": True,
        "service": settings.app_name,
        "version": settings.version,
        "deps": {
            "db": _check_db(),
            "llm": "configured" if settings.llm_api_key else "not_configured",
            "qdrant": "not_configured",  # Day5 接入向量库后再探测
        },
    }


@router.post("/api/admin/eval/run")
async def run_eval() -> dict:
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="评测未实现：Day8 做 eval/run_eval.py，先有 80 条评测集再谈指标",
    )
