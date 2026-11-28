"""跑意图分类的测试集，打印逐条结果 + 汇总。

用法：
    .venv/Scripts/python scripts/run_router_eval.py
    .venv/Scripts/python scripts/run_router_eval.py --min 9        # 改通过线
    .venv/Scripts/python scripts/run_router_eval.py --only 3       # 只跑第 3 条
    .venv/Scripts/python scripts/run_router_eval.py -v             # 失败时打印模型原始输出

判分规则（写在 check() 里，改规则就改那里）：
1. label 必须等于 expect；有 lenient_labels 时，label 落在 [expect] + lenient_labels 里也算命中
2. 有 lenient_labels 的题（信息不足型），额外要求 confidence < handoff 阈值——
   标签对但过度自信，仍然算错：这说明它会在不该自动处理的时候自动处理
3. 有 expected_slots 的题，要逐个核对槽位：标签对了但槽位抽错，下游工具一样会失败

退出码：全部达到 --min 返回 0，否则返回 1（方便以后接进 CI）
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402
from app.core.router import Intent, classify  # noqa: E402

CASES_FILE = ROOT / "tests" / "fixtures" / "router_cases.json"


def check(case: dict, intent: Intent) -> tuple[bool, str]:
    """返回 (是否通过, 不通过的原因)。"""
    expect = case["expect"]
    lenient = case.get("lenient_labels") or []
    allowed = [expect, *lenient]

    if intent.label not in allowed:
        return False, f"标签 {intent.label} 不在 {allowed}"

    # 信息不足型：标签在允许范围内还不够，必须低置信度
    if lenient and intent.confidence >= settings.handoff_confidence_threshold:
        return False, (
            f"置信度 {intent.confidence:.2f} 过高"
            f"（应 < {settings.handoff_confidence_threshold}，否则会误走自动流程）"
        )

    for key, want in (case.get("expected_slots") or {}).items():
        got = (intent.slots or {}).get(key)
        if got != want:
            return False, f"slots.{key} 期望 {want!r}，实际 {got!r}"

    return True, ""


async def run_one(case: dict, verbose: bool) -> tuple[bool, str, float]:
    started = time.perf_counter()
    try:
        intent = await classify(case["text"])
    except Exception as exc:  # noqa: BLE001 - 评测脚本要能跑完全部，不能一条崩了全停
        cost = time.perf_counter() - started
        return False, f"{exc.__class__.__name__}: {exc}", cost
    cost = time.perf_counter() - started
    ok, reason = check(case, intent)
    detail = f"got={intent.label} {intent.confidence:.2f}"
    if not ok:
        detail += f" | {reason}"
    return ok, detail, cost


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--min", type=int, default=10, help="通过线，默认 10")
    parser.add_argument("--only", type=int, default=0, help="只跑第 N 条（从 1 开始）")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    cases = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    if args.only:
        cases = [cases[args.only - 1]]

    passed = 0
    started = time.perf_counter()

    for idx, case in enumerate(cases, start=1):
        ok, detail, cost = await run_one(case, args.verbose)
        passed += int(ok)
        mark = "PASS" if ok else "FAIL"
        print(f"{mark} | {idx:>2}. {case['text'][:24]:<26} {detail}  ({cost:.1f}s)")
        if not ok and args.verbose:
            print(f"       期望: {case['expect']}   备注: {case.get('note', '')}")

    total = len(cases)
    elapsed = time.perf_counter() - started
    print("-" * 68)
    print(f"通过 {passed}/{total} | 耗时 {elapsed:.1f}s | 通过线 {args.min}")
    if passed < args.min:
        print("未达标。先看失败的那几条是『规则漏了 / 提示词定义模糊 / 句子本身有歧义』哪一类。")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
