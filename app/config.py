"""Application settings.

This is the only module that reads environment variables.
Every other module calls get_settings().
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

# Tests set this to True to stop background workers.
TESTING = False


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    APP_ENV: str = "dev"
    DATABASE_URL: str = "sqlite:///./data/app.db"

    TMS_BASE_URL: str = "https://d2fx6o52qv8n2b.cloudfront.net"
    TMS_API_KEY: str = ""
    RATE_LIMIT_PER_MINUTE: int = 30

    # String, not bool: hooks turn on only when the value is exactly "1".
    EVAL_HOOKS_ENABLED: str = "0"

    LLM_MODE: str = "live"
    LLM_PROVIDER: str = "openai"
    LLM_API_KEY: str = ""
    LLM_MODEL: str = ""
    LLM_BASE_URL: str = ""
    LLM_TIMEOUT_SECONDS: int = 20
    LLM_INPUT_COST_PAISE_PER_1K: int = 5
    LLM_OUTPUT_COST_PAISE_PER_1K: int = 15

    POLL_INTERVAL_SECONDS: int = 20
    SWEEP_INTERVAL_SECONDS: int = 30
    REMINDER_SECONDS: int = 1800
    NO_REPLY_HANDOFF_SECONDS: int = 3600
    RTO_WINDOW_HOURS: int = 24

    CONSOLE_PASSWORD: str = ""
    LOG_LEVEL: str = "INFO"

    @property
    def eval_hooks_on(self) -> bool:
        """True only when EVAL_HOOKS_ENABLED is exactly "1"."""
        return self.EVAL_HOOKS_ENABLED == "1"


@lru_cache
def get_settings() -> Settings:
    return Settings()


def workers_enabled() -> bool:
    """Background threads run in dev and prod. Never in tests."""
    settings = get_settings()
    return settings.APP_ENV != "test" and not TESTING
