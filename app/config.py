"""集中配置：环境变量、模型、预算与策略参数。

原则：任何「魔法数字」都放这里，不要散落在业务代码里；调参改 .env 即可，不用改代码。
"""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 应用
    app_name: str = "电商售后客服 Agent"
    version: str = "0.1.0"
    log_level: str = "INFO"

    # 数据库
    db_path: Path = BASE_DIR / "data" / "after_sale.db"

    # 大模型（OpenAI 兼容协议；换供应商只改这三行）
    # 默认值 = 我实际在用的服务，避免别人 clone 后没配 .env 时去敲 OpenAI 拿到 401
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_api_key: str = ""                  # 密钥只从 .env 读，绝不写默认值
    llm_model: str = "deepseek-flash"       # .env 里可以覆盖成 deepseek-flash / reasoner
    llm_timeout_s: float = 30.0
    llm_max_retries: int = 2               # 首次 1 次 + 重试 2 次 = 最多 3 次尝试

    # 单价（元 / 千 token）。官方价按"元/百万 token"标，这里已经除以 1000 换算好。
    # 取**高峰时段、缓存未命中**的价格 —— 故意按最贵的情况算，得到一个成本上界；
    #   空闲时段这两个数减半；缓存命中的输入价几乎为 0（便宜 50 倍）。
    #   所以：晚上跑评测的实际花费 = 这里算出来的约一半。
    llm_price_in_per_1k: float = 0.002     # 高峰未命中输入：2 元/百万
    llm_price_out_per_1k: float = 0.008    # 高峰输出：8 元/百万

    # ---- 策略参数：默认值来自设计阶段的假设，部分已用评测集校准（见 eval/README.md） ----
    max_steps: int = 6                     # Agent 单轮最多几步
    context_budget_tokens: int = 6000      # 超了触发记忆摘要
    handoff_confidence_threshold: float = 0.6   # 低于此置信度走转人工确认
    refund_amount_limit: float = 500.0     # 超过必须转人工
    # 引用校验分三级（2026-12-05 改：原来单一阈值 0.25 会让 0.6~0.75 的回答随机升降级）
    # 消融开关（只为实验服务，默认值 = 当前线上行为）
    gate_guard: bool = True     # False 时完全跳过引用校验降级
    gate_topk: int = 5          # search_policy 的默认召回条数

    citation_hard_floor: float = 0.4    # 支持率低于此值 → 降级转人工（几乎没依据）
    citation_warn_floor: float = 0.75   # 低于此值 → 只记警告，不降级（缺一两句引用）


settings = Settings()
