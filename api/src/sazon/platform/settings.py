"""Application settings, read from environment variables (prefix ``SAZON_``) or a ``.env`` file."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SAZON_", env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./sazon.db"
    # DBOS system database (workflow checkpoints + schedules). SQLite for the build,
    # Postgres in production (it can share the app's Postgres under its own schema).
    dbos_system_database_url: str = "sqlite:///./sazon_dbos.sqlite"
    dbos_log_level: str = "WARNING"
    # How often the re-engagement sweep runs (cron; a sixth leading field means seconds).
    nudge_sweep_schedule: str = "*/5 * * * *"
    # PydanticAI model strings, e.g. "anthropic:claude-haiku-5-5", "openai:...", "ollama:...".
    # The final choice is made by the eval harness (APPROACH.md §2c). Each agent can override
    # the default; the fallback is tried when the primary provider fails.
    llm_model: str = "anthropic:claude-haiku-5-5"
    llm_extraction_model: str | None = None
    llm_reply_model: str | None = None
    llm_summary_model: str | None = None
    llm_fallback_model: str | None = None
    llm_timeout_seconds: float = 20.0
    cors_origins: list[str] = ["http://localhost:5173"]
    # Reference data: service areas, FAQ and message templates (api/data/).
    data_dir: Path = Path(__file__).resolve().parents[3] / "data"
    # Linked from the greeting, next to the consent request. Placeholder until the client's
    # privacy notice exists.
    privacy_url: str = "https://gruposazon.example/privacidad"


@lru_cache
def get_settings() -> Settings:
    return Settings()
