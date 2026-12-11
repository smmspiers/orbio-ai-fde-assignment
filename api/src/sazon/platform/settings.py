"""Application settings, read from environment variables (prefix ``SAZON_``) or the repository's
``.env`` file. The environment wins over the file.
"""

import os
import re
from functools import lru_cache
from pathlib import Path

from dotenv import dotenv_values
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[4]  # the repository
ENV_FILE = ROOT / ".env"
_RELATIVE_SQLITE = "sqlite:///./"

# Provider credentials PydanticAI reads from the environment, e.g. ANTHROPIC_API_KEY.
_PROVIDER_KEY = re.compile(r"[A-Z][A-Z0-9_]*_API_KEY")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SAZON_", env_file=ENV_FILE, extra="ignore")

    database_url: str = "sqlite:///./sazon.sqlite"
    # DBOS system database (workflow checkpoints + schedules). SQLite for the build,
    # Postgres in production (it can share the app's Postgres under its own schema).
    dbos_system_database_url: str = "sqlite:///./sazon_dbos.sqlite"
    dbos_log_level: str = "WARNING"
    # How often the re-engagement sweep runs (cron; a sixth leading field means seconds).
    nudge_sweep_schedule: str = "*/5 * * * *"
    # PydanticAI model strings, e.g. "anthropic:claude-haiku-5-5", "openai:...", "ollama:...".
    # The final choice is made by the eval harness (architecture.md §2c). Each agent can override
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
    # Voice: speech-to-text and text-to-speech models (pnpm models:fetch). Voice is offered when
    # they are there; set SAZON_VOICE=false to skip loading them.
    voice: bool = True
    speech_models_dir: Path = ROOT / "models"
    # Linked from the greeting, next to the consent request. Placeholder until the client's
    # privacy notice exists.
    privacy_url: str = "https://gruposazon.example/privacidad"

    @field_validator("database_url", "dbos_system_database_url")
    @classmethod
    def _sqlite_from_the_root(cls, url: str) -> str:
        """A relative SQLite path means the repository root, so the dev server (run from the
        root) and Alembic (run from ``api/``) use the same file."""
        if url.startswith(_RELATIVE_SQLITE):
            return f"sqlite:///{ROOT / url.removeprefix(_RELATIVE_SQLITE)}"
        return url


def export_provider_keys(settings: Settings) -> None:
    """Copy provider API keys from the ``.env`` file into the environment, where PydanticAI's
    providers look for them; a key already in the environment is left alone.
    """
    env_file = settings.model_config.get("env_file")
    if not isinstance(env_file, Path) or not env_file.is_file():
        return
    for name, value in dotenv_values(env_file).items():
        if value and _PROVIDER_KEY.fullmatch(name):
            os.environ.setdefault(name, value)


@lru_cache
def get_settings() -> Settings:
    return Settings()
