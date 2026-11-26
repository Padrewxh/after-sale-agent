"""批量评测 + 指标计算 + 报告输出。

验收标准（技术方案 §2 模块 #14、§7）：
- run(dataset, config) -> Report
- 六个指标 + 分难度明细 + 失败样本清单
- 每次跑完写 eval_runs 表，便于做消融对比
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Report:
    config: str
    n_cases: int = 0
    metrics: dict[str, float] = field(default_factory=dict)
    by_difficulty: dict[str, dict[str, float]] = field(default_factory=dict)
    failures: list[dict] = field(default_factory=list)


async def run(dataset: Path, config: str = "baseline") -> Report:
    raise NotImplementedError("Day8 实现：先有 80 条评测集，再写执行器")
