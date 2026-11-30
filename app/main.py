"""FastAPI 入口：中间件（request_id / 计时）、路由注册。

Day1 目标：uvicorn 能起来，GET /healthz 返回 ok。
"""

from __future__ import annotations

import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api import admin, chat
from app.config import settings

logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("app")

class UTF8JSONResponse(JSONResponse):
    """显式声明字符集。

    默认的 application/json 不带 charset，浏览器会按 UTF-8 猜对，
    但 PowerShell 的 Invoke-RestMethod 等客户端会按系统 ANSI（GBK）解码，
    中文响应就变成乱码。声明 charset 是 API 质量的一部分，不是可选项。
    """

    media_type = "application/json; charset=utf-8"


app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    default_response_class=UTF8JSONResponse,
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    """给每个请求打 request_id 并计时，异常也统一带上 request_id。"""
    request_id = request.headers.get("X-Request-ID") or f"req_{uuid.uuid4().hex[:8]}"
    request.state.request_id = request_id
    started = time.perf_counter()

    try:
        response = await call_next(request)
    except Exception:  # noqa: BLE001 - 兜底，避免栈信息直接吐给用户
        logger.exception("unhandled error | request_id=%s path=%s", request_id, request.url.path)
        return JSONResponse(
            status_code=500,
            content={"request_id": request_id, "error": "internal_error"},
        )

    latency_ms = (time.perf_counter() - started) * 1000
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Latency-Ms"] = f"{latency_ms:.1f}"
    logger.info(
        "%s %s -> %s | %.1fms | request_id=%s",
        request.method, request.url.path, response.status_code, latency_ms, request_id,
    )
    return response


app.include_router(admin.router)
app.include_router(chat.router)


@app.get("/", tags=["meta"])
async def root() -> dict:
    return {
        "service": settings.app_name,
        "version": settings.version,
        "docs": "/docs",
        "healthz": "/healthz",
    }
