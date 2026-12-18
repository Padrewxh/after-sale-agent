"""FastAPI 入口：中间件（request_id / 计时 / UTF-8 响应）、路由注册、启动引导。

启动时 _bootstrap 会在数据库或索引缺失时自动建库灌数、重建索引（云端临时磁盘重启后靠它）。
"""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api import admin, chat
from app.config import BASE_DIR, settings

logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("app")


def _bootstrap() -> None:
    """启动引导：把"运行时才需要的东西"准备好。

    为什么需要（部署时踩过的坑）：
    免费 PaaS 的容器文件系统是临时的，重启就清空。而 data/after_sale.db 和
    data/index/bm25.pkl 都被 .gitignore 排除（二进制不该进仓库），
    所以服务起来后会出现"接口能通、但一条订单都查不到、检索全空"。

    这里一次性解决三件事：
      1. 数据库不存在 → 建库 + 灌 50 条模拟订单
      2. 索引不存在 → 重建 BM25 索引
      3. 预热 → 首个请求不必再等 jieba 建词典（实测 368ms）
    """
    if not Path(settings.db_path).exists():
        logger.info("数据库不存在，开始初始化：%s", settings.db_path)
        for script in ("scripts/init_db.py", "scripts/gen_orders.py"):
            path = BASE_DIR / script
            if path.exists():
                subprocess.run([sys.executable, str(path)], cwd=str(BASE_DIR), check=True)
                logger.info("已执行 %s", script)

    try:
        from app.rag.ingest import INDEX_FILE, build_index

        if not INDEX_FILE.exists():
            logger.info("检索索引不存在，开始重建")
            build_index()
        from app.rag.retriever import _index

        _index()            # 预热：加载索引 + jieba 词典
        logger.info("检索索引已就绪")
    except Exception:       # noqa: BLE001 - 知识库缺失不应阻止服务启动
        logger.exception("索引初始化失败，政策检索将不可用")


@asynccontextmanager
async def lifespan(app: FastAPI):
    _bootstrap()
    yield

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
    lifespan=lifespan,
)

# 可选访问口令：设置了 DEMO_KEY 环境变量才生效。
# 为什么需要：部署到公网后，任何人都能调 /api/chat 并用掉你的模型额度。
# 演示期间设一个口令，前端带上 X-Demo-Key 头即可；本地不设则该检查完全跳过。
DEMO_KEY = os.getenv("DEMO_KEY", "").strip()


@app.middleware("http")
async def demo_key_guard(request: Request, call_next):
    if DEMO_KEY and request.url.path.startswith("/api/"):
        if request.headers.get("X-Demo-Key") != DEMO_KEY:
            return JSONResponse(
                status_code=401,
                content={"error": "unauthorized", "hint": "需要在请求头带 X-Demo-Key"},
            )
    return await call_next(request)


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
