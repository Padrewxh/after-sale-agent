"""连通性自检：确认 key 能用、模型能回话、能拿到 usage。

用法：
    .venv/Scripts/python scripts/check_llm.py

这个脚本故意写得很笨（只用 httpx 发一次原始请求），因为它的作用是**排查**，不是生产代码。
你的 app/llm/client.py 比它多了三件事，别拿它当 client.py 抄：
    1. 重试（指数退避 2 次）      2. 成本计算（token × 单价）      3. 结构化日志
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402


def main() -> int:
    if not settings.llm_api_key or settings.llm_api_key.startswith("sk-xxxx"):
        print("[x] .env 里的 LLM_API_KEY 还是占位符，先把真 key 填进去")
        return 1

    url = f"{settings.llm_base_url.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.llm_api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": settings.llm_model,
        "messages": [
            {"role": "system", "content": "你是售后客服助手，只输出 JSON，不要解释。"},
            {"role": "user", "content": "把这句话分类，输出 {\"label\": \"...\"}：我上周买的耳机还没到"},
        ],
        "temperature": 0.3,
        # 推理型模型（deepseek-flash / reasoner 类）先"思考"再输出，思考也吃 token。
        # 给太小会得到半截 JSON —— 这是"解析失败"最常见的原因，不是模型不听话。
        "max_tokens": 512,
    }

    print(f"请求 {url}")
    print(f"模型 {settings.llm_model}")

    started = time.perf_counter()
    try:
        resp = httpx.post(url, headers=headers, json=payload, timeout=30.0)
    except httpx.TimeoutException:
        print("[x] 超时。检查网络，或把 timeout 调大")
        return 1
    except httpx.HTTPError as exc:
        print(f"[x] 网络错误：{exc.__class__.__name__}: {exc}")
        return 1
    latency_ms = (time.perf_counter() - started) * 1000

    print(f"HTTP {resp.status_code} | {latency_ms:.0f}ms")

    if resp.status_code != 200:
        # 这三种错误你一定会遇到一次，先认脸：
        hints = {
            401: "key 错 / 多了空格 / 已被删除",
            402: "余额不足，去充值",
            404: "base_url 或 model 名字不对",
            429: "限流或并发过高，等几秒再试",
        }
        print(f"[x] {hints.get(resp.status_code, '看下面的原文')}")
        print(resp.text[:500])
        return 1

    data = resp.json()
    content = data["choices"][0]["message"]["content"]
    usage = data.get("usage", {})

    print("\n--- 模型回复 ---")
    print(content)
    print("\n--- usage（成本就从这三个数算）---")
    print(json.dumps(usage, ensure_ascii=False))
    print("\nOK：key 可用。下一步是把它包装成 client.py，加上重试和成本计量。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
