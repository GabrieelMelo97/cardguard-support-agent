"""Centralized configuration via Pydantic Settings."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["local", "dev", "prod"] = "local"
    log_level: str = "INFO"

    # LLM Provider configuration (provider-agnostic)
    llm_provider: Literal["deterministic", "gemini", "openai", "anthropic"] = "deterministic"
    llm_model: str = "gemini-2.5-flash"
    gemini_api_key: str = ""
    openai_api_key: str = ""
    anthropic_api_key: str = ""

    # Optional GCP Vertex AI
    gcp_project_id: str = ""
    gcp_region: str = "us-central1"

    # Persistence paths (local-first SQLite; Cloud SQL PostgreSQL in GCP)
    database_path: str = "data/cardguard.db"
    checkpoint_db_path: str = "data/checkpoints.db"

    # Agent safety & FinOps budgets
    agent_max_steps: int = Field(default=6, ge=1, le=20)
    agent_max_tool_calls: int = Field(default=5, ge=1, le=15)
    agent_max_cost_usd: float = Field(default=0.05, gt=0.0)
    agent_tool_timeout_seconds: float = Field(default=10.0, gt=0.5)

    # Versioning for observability
    agent_version: str = "1.0.0"
    prompt_version: str = "v1.0.0"

    # API & UI
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    api_base_url: str = Field(default="http://localhost:8000", alias="API_BASE_URL")

    def ensure_data_dirs(self) -> None:
        """Ensure parent directories for SQLite databases exist."""
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        Path(self.checkpoint_db_path).parent.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    settings = Settings()
    settings.ensure_data_dirs()
    return settings
