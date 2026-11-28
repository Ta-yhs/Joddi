"""Application configuration loaded from environment variables via Pydantic Settings."""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_ENV_FILE = Path(__file__).resolve().parents[4] / ".env"


class Settings(BaseSettings):
    """Central typed settings for Joddi Lite."""

    model_config = SettingsConfigDict(
        env_file=str(ROOT_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_env: Literal["development", "test", "production"] = "development"
    app_debug: bool = False
    app_host: str = "0.0.0.0"  # noqa: S104
    app_port: int = 8000
    log_level: str = "INFO"
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://localhost:8080"]
    )
    default_timezone: str = "Asia/Vientiane"

    # PostgreSQL (separate runtime app role vs migration role per FR-LED-002)
    database_url: str = "postgresql+asyncpg://joddi_app:joddi_app_dev_pw@localhost:5432/joddi_dev"
    database_migration_url: str = (
        "postgresql+asyncpg://joddi_migrator:joddi_migrator_dev_pw@localhost:5432/joddi_dev"
    )
    database_pool_size: int = 10
    database_max_overflow: int = 20

    # Redis (rate limiting only; banking continues if Redis is unavailable)
    redis_url: str = "redis://localhost:6379/0"

    # Security & Cookies
    jwt_secret_key: str = "dev-only-change-me-to-a-32-char-random-secret"  # noqa: S105
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"

    # Transaction Limits per Currency (SRS Section 5.6)
    limit_per_txn_max_lak: Decimal = Decimal("20000000")
    limit_per_txn_max_usd: Decimal = Decimal("1000.00")
    limit_per_txn_max_thb: Decimal = Decimal("32000.00")

    limit_daily_outgoing_max_lak: Decimal = Decimal("40000000")
    limit_daily_outgoing_max_usd: Decimal = Decimal("2000.00")
    limit_daily_outgoing_max_thb: Decimal = Decimal("65000.00")

    limit_simulated_deposit_max_lak: Decimal = Decimal("100000000")
    limit_simulated_deposit_max_usd: Decimal = Decimal("5000.00")
    limit_simulated_deposit_max_thb: Decimal = Decimal("160000.00")

    # AI Assistant (DeepSeek / Gemini / NVIDIA NIM OpenAI-compatible + Mock provider)
    ai_provider: Literal["deepseek", "gemini", "nvidia", "mock"] = "mock"
    ai_api_key: str = ""
    ai_base_url: str = "https://api.deepseek.com"
    ai_model: str = "deepseek-chat"
    ai_timeout_seconds: float = 30.0
    ai_rate_limit_per_minute: int = 10
    ai_rate_limit_per_day: int = 200


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
