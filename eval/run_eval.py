"""跑评测集：逐条调 agent → 判定 → 汇总六个指标。

用法：
    .venv/Scripts/python -m eval.run_eval                # 跑全部
    .venv/Scripts/python -m eval.run_eval --limit 5       # 只跑前 5 条
    .venv/Scripts/python -m eval.run_eval --only p02      # 只跑一条
    .venv/Scripts/python -m eval.run_eval --save          # 结果存 eval/runs/<时间>.json

判定口径（写在 judge 里，改口径就改那里）：
    pass    = 关键词全中 + 工具对 + 引用符合要求
    partial = 关键词中一部分，或工具对但引用缺
    fail    = 关键词全不中 / 工具选错 / 编造
    → 任务完成率 = pass / 总数（partial 不计 0.5，单列）

为什么关键词匹配前要 norm()：
模型答"首重1kg"（无空格）而 gold 写"首重 1kg"时，不做规范化就会把正确答案判错——
那时候你测的是模型的排版习惯，不是它知不知道规则。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.core.agent import run as agent_run  # noqa: E402

DATASET = ROOT / "eval" / "dataset.jsonl"
RUNS_DIR = ROOT / "eval" / "runs"


def norm(text: str) -> str:
    """去空白 + 全角转半角 + 小写。关键词匹配前必须调用。"""
    text = "".join(
        chr(ord(c) - 0xFEE0) if 0xFF01 <= ord(c) <= 0xFF5E else c for c in text or ""
    )
    return re.sub(r"\s+", "", text).lower()


def p95(values: list[float]) -> float:
    """95 分位。不要用 max 代替——一个离群值会把 max 拉飞。"""
    if not values:
        return 0.0
    s = sorted(values)
    return s[max(0, round(0.95 * (len(s) - 1)))]


def judge(case: dict, result) -> tuple[str, list[str]]:
    reasons: list[str] = []
    reply_n = norm(result.reply or "")

    # ① 工具：expect_tools=[] 表示"不该调工具"，调了就是错
    used = [s.tool for s in result.steps]
    if sorted(used) != sorted(case["expect_tools"]):
        reasons.append(f"工具错：期望 {case['expect_tools']} 实际 {used}")

    # ② 关键词
    hit = [k for k in case["gold_keywords"] if norm(k) in reply_n]
    all_hit = len(hit) == len(case["gold_keywords"])

    # ③ 引用
    guard = (result.usage or {}).get("guard") or {}
    guard_ok = guard.get("ok", True)
    if case["must_cite"] and not guard_ok:
        reasons.append("该带引用但 guard 未通过")

    if not reasons and all_hit:
        return "pass", []

    if not hit:
        reasons.append("关键词全不中")
        return "fail", reasons

    if not all_hit:
        reasons.append(f"关键词部分命中 {hit}/{case['gold_keywords']}")
        return "partial", reasons

    return "partial", reasons       # 关键词全中但有其他原因（工具/引用）


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", type=str, default="")
    ap.add_argument("--save", action="store_true")
    args = ap.parse_args()

    cases = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.only:
        cases = [c for c in cases if c["id"] == args.only]
    if args.limit:
        cases = cases[: args.limit]

    rows = []
    started = time.perf_counter()
    print(f"{'判定':8} {'id':5} {'步数':4} {'延迟':>7} {'成本':>9}  说明")
    print("-" * 88)

    for case in cases:
        session_id = f"eval_{case['id']}_{int(time.time())}"
        # 多轮题：只有最后一轮看回答，前面几轮只喂进去建立上下文
        result = None
        for turn in case["turns"]:
            result = await agent_run(session_id, turn)

        verdict, reasons = judge(case, result)
        usage = result.usage or {}
        m = re.search(r"¥?\s*([\d.]+)", "")  # 占位，避免 lint
        print(
            f"{verdict:8} {case['id']:5} {usage.get('steps', 0):>4} "
            f"{result.latency_ms:>6.0f}ms {usage.get('cost_cny', 0):>8.5f}  "
            f"{'；'.join(reasons)[:46]}"
        )
        rows.append({"case": case, "result": result, "verdict": verdict, "reasons": reasons})

    elapsed = time.perf_counter() - started
    total = len(rows)
    n_pass = sum(1 for r in rows if r["verdict"] == "pass")
    n_partial = sum(1 for r in rows if r["verdict"] == "partial")
    cite_cases = [r for r in rows if r["case"]["must_cite"]]
    rates = [
        ((r["result"].usage or {}).get("guard") or {}).get("support_rate", 0.0) for r in cite_cases
    ]
    steps = [(r["result"].usage or {}).get("steps", 0) for r in rows]
    lat = [r["result"].latency_ms for r in rows]
    costs = [(r["result"].usage or {}).get("cost_cny", 0.0) for r in rows]

    print("-" * 88)
    print(f"任务完成率   {n_pass}/{total} = {n_pass / total:.1%}")
    print(f"部分正确率   {n_partial}/{total} = {n_partial / total:.1%}   （不计入通过率）")
    print(f"引用支持率   {sum(rates) / len(rates):.1%}   （{len(cite_cases)} 条 must_cite）" if rates else "引用支持率   -")
    print(f"平均步数     {sum(steps) / total:.1f}")
    print(f"P95 延迟     {p95(lat):.0f}ms")
    print(f"单轮成本     ¥{sum(costs) / total:.5f}")
    print(f"总耗时       {elapsed:.1f}s｜总花费 ¥{sum(costs):.5f}")

    if args.save:
        RUNS_DIR.mkdir(parents=True, exist_ok=True)
        out = RUNS_DIR / f"{datetime.now():%Y%m%d_%H%M%S}.json"
        out.write_text(
            json.dumps(
                {
                    "finished_at": f"{datetime.now():%Y-%m-%d %H:%M:%S}",
                    "summary": {
                        "total": total, "pass": n_pass, "partial": n_partial,
                        "task_rate": round(n_pass / total, 4),
                        "cite_rate": round(sum(rates) / len(rates), 4) if rates else None,
                        "avg_steps": round(sum(steps) / total, 2),
                        "p95_latency_ms": round(p95(lat), 1),
                        "avg_cost_cny": round(sum(costs) / total, 6),
                    },
                    "details": [
                        {
                            "id": r["case"]["id"], "verdict": r["verdict"],
                            "reasons": r["reasons"], "reply": r["result"].reply,
                        }
                        for r in rows
                    ],
                },
                ensure_ascii=False, indent=2,
            ),
            encoding="utf-8",
        )
        print(f"结果已存 {out}")

    return 0 if n_pass == total else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
