"""Day1 冒烟测试：服务能起、健康检查通、未实现的接口明确返回 501。

跑法：
    .venv\\Scripts\\python -m pytest -q

注意：这里测的是「骨架没坏」，不是业务正确性。
工具参数校验 / 循环终止 / 转人工触发这三类测试，等对应模块实现后再写。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import BASE_DIR
from app.main import app

client = TestClient(app)


def test_healthz_ok():
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json()["ok"] is True


def test_request_id_echoed():
    resp = client.get("/healthz", headers={"X-Request-ID": "req_test123"})
    assert resp.headers["X-Request-ID"] == "req_test123"


def test_latency_header_present():
    resp = client.get("/healthz")
    assert float(resp.headers["X-Latency-Ms"]) >= 0.0


def test_chat_validates_missing_message():
    """接口已实现，但参数校验必须还在：缺 message 应 422，而不是 200 或 500。

    故意不测"正常对话"——那会真调模型，让单测变慢且花钱。
    联网的行为放到 scripts/ 的手工验收或评测脚本里。
    """
    resp = client.post("/api/chat", json={"user_id": "u_1"})
    assert resp.status_code == 422


def test_schema_has_seven_tables():
    sql = (BASE_DIR / "db" / "schema.sql").read_text(encoding="utf-8")
    conn = sqlite3.connect(":memory:")
    conn.executescript(sql)
    names = {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    conn.close()
    assert names == {
        "orders", "order_items", "shipments", "tickets",
        "sessions", "messages", "eval_runs",
    }


def test_idempotency_key_is_unique():
    """幂等键唯一约束是防重复建单的关键，别被人误删。"""
    sql = (BASE_DIR / "db" / "schema.sql").read_text(encoding="utf-8")
    assert "idempotency_key TEXT UNIQUE" in sql
