"""跑评测集：逐条调 agent → 判定 → 汇总六个指标。

用法：
    .venv/Scripts/python -m eval.run_eval                     # 每条跑 1 次
    .venv/Scripts/python -m eval.run_eval --repeat 3          # 跑 3 次取多数（正式口径）
    .venv/Scripts/python -m eval.run_eval --limit 5           # 只跑前 5 条
    .venv/Scripts/python -m eval.run_eval --only p02          # 只跑一条
    .venv/Scripts/python -m eval.run_eval --save              # 结果存 eval/runs/<时间>.json

判定口径（改口径就改 judge）：
    pass    = 关键词全中 + 工具对 + 引用符合 must_cite
    partial = 关键词部分命中，或关键词全中但工具/引用有问题
    fail    = 关键词全不中 / 工具选错 / 编造
    任务完成率 = pass / 总数（partial 不计 0.5，单列）

为什么有 --repeat（2026-12-04 定）：
真实实测中同一道题三次得到 pass / fail / fail——单次结果可能只是运气。
口径：跑 3 次取多数；3 次不一致的题标 flaky 单独统计。
不取"最好的一次"，那是挑运气，不是量稳定性。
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

from app.core import memory  # noqa: E402
from app.core.agent import run as agent_run  # noqa: E402

DATASET = ROOT / "eval" / "dataset.jsonl"
RUNS_DIR = ROOT / "eval" / "runs"


def norm(text: str) -> str:
    """去空白 + 全角转半角 + 小写。关键词匹配前必须调用，
    否则测的是模型的排版习惯（"首重1kg" vs "首重 1kg"），不是知识。"""
    text = "".join(
        chr(ord(c) - 0xFEE0) if 0xFF01 <= ord(c) <= 0xFF5E else c for c in text or ""
    )
    # 去掉 markdown 强调符和引用编号：模型爱写 **已关闭**、已关闭[1]，不该因此判错
    text = text.replace("*", "").replace("`", "")
    text = re.sub(r"\[\d+\]", "", text)
    return re.sub(r"\s+", "", text).lower()


def p95(values: list[float]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[max(0, round(0.95 * (len(s) - 1)))]


def judge(case: dict, result) -> tuple[str, list[str]]:
    reasons: list[str] = []
    reply_n = norm(result.reply or "")

    # ① 工具：expect_tools=[] 表示"不该调工具"，调了就是错
    # tools_rule=contains 表示"至少要调到这些"，多云了一个相关工具不算错
    # （订单题里多查一次物流是合理的，不该判错）
    used = [s.tool for s in result.steps]
    expect = case["expect_tools"]
    if case.get("tools_rule") == "any":
        pass          # 不校验工具：这条题考的是"别编造"，用什么工具无所谓
    elif case.get("tools_rule") == "contains":
        missing = [t for t in expect if t not in used]
        if missing:
            reasons.append(f"少调了{missing}，实际{used}")
    elif sorted(used) != sorted(expect):
        reasons.append(f"工具错：期望{expect}实际{used}")

    # ② 关键词。支持同义词组："签收当天|签收之日|签收日起" 命中任一即可。
    # 为什么需要：书面语和口语会被换掉（"之日起"→"当天"），而这些字不是内容，是腔调。
    def _hit_one(spec: str) -> bool:
        return any(norm(opt) in reply_n for opt in spec.split("|"))

    hit = [k for k in case["gold_keywords"] if _hit_one(k)]
    all_hit = len(hit) == len(case["gold_keywords"])

    # ③ 引用
    guard = (result.usage or {}).get("guard") or {}
    if case["must_cite"] and not guard.get("ok", True):
        reasons.append("该带引用但guard未通过")

    if not reasons and all_hit:
        return "pass", []
    if not hit:
        reasons.append("关键词全不中")
        return "fail", reasons
    if not all_hit:
        reasons.append(f"关键词部分命中{len(hit)}/{len(case['gold_keywords'])}")
        return "partial", reasons
    return "partial", reasons


async def run_case(case: dict, repeat: int) -> dict:
    """跑一条题 repeat 次，取多数判定，并标记 flaky。"""
    verdicts: list[str] = []
    reasons_last: list[str] = []
    runs: list[dict] = []

    for i in range(repeat):
        # 每次用不同 session，避免上一轮的记忆污染这一轮
        session_id = f"eval_{case['id']}_{i}_{int(time.time())}"
        result = None
        all_steps: list = []
        for turn in case["turns"]:
            # 必须和生产链路一致：api/chat.py 会先取历史再调 agent。
            # 之前漏了这一步，多轮题测的其实是"没有记忆的 Agent"，
            # 结论（多轮只有 40%）从根上就是错的。
            _, history = await memory.build(session_id)
            result = await agent_run(session_id, turn, history=history)
            all_steps.extend(result.steps)      # 多轮题要把各轮工具累计起来判
            await memory.append(session_id, {"role": "user", "content": turn})
            await memory.append(session_id, {"role": "assistant", "content": result.reply})
        result.steps = all_steps

        verdict, reasons = judge(case, result)
        verdicts.append(verdict)
        reasons_last = reasons
        usage = result.usage or {}
        runs.append(
            {
                "verdict": verdict,
                "reasons": reasons,
                "reply": result.reply,
                "latency_ms": result.latency_ms,
                "steps": usage.get("steps", 0),
                "cost_cny": usage.get("cost_cny", 0.0),
                "cite_rate": (usage.get("guard") or {}).get("support_rate"),
            }
        )

    return {
        "id": case["id"],
        "type": case["type"],
        "verdict": Counter(verdicts).most_common(1)[0][0],
        "verdicts": verdicts,
        "flaky": len(set(verdicts)) > 1,
        "reasons": reasons_last,
        "must_cite": case["must_cite"],
        "latency_ms": sum(r["latency_ms"] for r in runs) / len(runs),
        "steps": sum(r["steps"] for r in runs) / len(runs),
        "cost_cny": sum(r["cost_cny"] for r in runs) / len(runs),
        "cite_rate": runs[-1]["cite_rate"],
        "reply": runs[-1]["reply"],
    }


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", type=str, default="")
    ap.add_argument("--ids", type=str, default="", help="逗号分隔，只跑这几条：--ids p07,p08")
    ap.add_argument("--repeat", type=int, default=1, help="每条跑几次取多数；正式口径 3")
    ap.add_argument("--save", action="store_true")
    args = ap.parse_args()

    cases = [
        json.loads(line)
        for line in DATASET.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if args.only:
        cases = [c for c in cases if c["id"] == args.only]
    if args.ids:
        want = {x.strip() for x in args.ids.split(",") if x.strip()}
        cases = [c for c in cases if c["id"] in want]
    if args.limit:
        cases = cases[: args.limit]

    print(
        f"共 {len(cases)} 条｜每条跑 {args.repeat} 次｜类型 "
        f"{dict(Counter(c['type'] for c in cases))}"
    )
    print(f"{'判定':9}{'id':6}{'结果':>6}{'步数':>5}{'延迟':>8}{'成本':>8}  说明")
    print("-" * 94)

    rows = []
    started = time.perf_counter()
    for case in cases:
        row = await run_case(case, args.repeat)
        rows.append(row)
        mark = "⚠" if row["flaky"] else " "
        # pass/partial 首字母都是 p，必须用不同字母，否则看不出哪次 partial
        abbr = {"pass": "P", "partial": "A", "fail": "F"}
        seq = "".join(abbr.get(v, "?") for v in row["verdicts"])
        print(
            f"{row['verdict']:8}{mark} {row['id']:5}{seq:>6}{row['steps']:>5.1f}"
            f"{row['latency_ms']:>7.0f}ms{row['cost_cny']:>7.5f}  "
            f"{'；'.join(row['reasons'])[:38]}"
        )

    elapsed = time.perf_counter() - started
    total = len(rows)
    n_pass = sum(1 for r in rows if r["verdict"] == "pass")
    n_partial = sum(1 for r in rows if r["verdict"] == "partial")
    flaky = [r["id"] for r in rows if r["flaky"]]
    cite_rows = [r for r in rows if r["must_cite"] and r["cite_rate"] is not None]
    rates = [r["cite_rate"] for r in cite_rows]
    total_cost = sum(r["cost_cny"] for r in rows) * args.repeat

    print("-" * 94)
    print(f"任务完成率   {n_pass}/{total} = {n_pass / total:.1%}")
    print(f"部分正确率   {n_partial}/{total} = {n_partial / total:.1%}   （不计入通过率）")
    if rates:
        print(f"引用支持率   {sum(rates) / len(rates):.1%}   （{len(cite_rows)} 条 must_cite）")
    print(f"平均步数     {sum(r['steps'] for r in rows) / total:.1f}")
    print(f"P95 延迟     {p95([r['latency_ms'] for r in rows]):.0f}ms")
    print(f"单轮成本     ¥{sum(r['cost_cny'] for r in rows) / total:.5f}")
    print(
        f"flaky        {len(flaky)}/{total} = {len(flaky) / total:.1%}"
        f"{('  → ' + ', '.join(flaky[:8])) if flaky else ''}"
    )
    print(f"耗时 {elapsed:.0f}s｜花费 ¥{total_cost:.4f}｜repeat={args.repeat}")

    if args.save:
        RUNS_DIR.mkdir(parents=True, exist_ok=True)
        out = RUNS_DIR / f"{datetime.now():%Y%m%d_%H%M%S}_r{args.repeat}.json"
        out.write_text(
            json.dumps(
                {
                    "finished_at": f"{datetime.now():%Y-%m-%d %H:%M:%S}",
                    "repeat": args.repeat,
                    "summary": {
                        "total": total,
                        "pass": n_pass,
                        "partial": n_partial,
                        "task_rate": round(n_pass / total, 4),
                        "cite_rate": round(sum(rates) / len(rates), 4) if rates else None,
                        "avg_steps": round(sum(r["steps"] for r in rows) / total, 2),
                        "p95_latency_ms": round(p95([r["latency_ms"] for r in rows]), 1),
                        "avg_cost_cny": round(sum(r["cost_cny"] for r in rows) / total, 6),
                        "flaky": flaky,
                    },
                    "details": rows,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"结果已存 {out.relative_to(ROOT)}")

    return 0 if n_pass == total else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
