"""集中配置：环境变量、模型、预算参数。

原则：任何「魔法数字」都放这里，不要散落在业务代码里。
Day2 之后调参，改 .env 即可，不用改代码。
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

    # 大模型（OpenAI 兼容）
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"

    # ---- 策略参数：都是设计阶段的假设值，Day2 起用真实数据校准 ----
    max_steps: int = 6                     # Agent 单轮最多几步
    context_budget_tokens: int = 6000      # 超了触发记忆摘要
    handoff_confidence_threshold: float = 0.6   # 低于此置信度走转人工确认
    refund_amount_limit: float = 500.0     # 超过必须转人工
    citation_unsupported_threshold: float = 0.25  # 引用不支持率超此值触发重写


settings = Settings()
