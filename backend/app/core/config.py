"""Application settings loaded from environment variables."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime configuration for the VERITAS backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "VERITAS API"
    app_env: str = "development"
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:3000"

    database_url: str = "sqlite+aiosqlite:///./veritas.db"
    redis_url: str = ""

    gemini_api_key: str = ""
    openai_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1"

    crossref_mailto: str = "team@code-blooded.dev"
    s2_api_key: str = ""
    uspto_api_key: str = ""
    ncbi_api_key: str = ""
    tavily_api_key: str = ""

    max_critic_loops: int = 2
    nli_entailment_threshold: float = 0.90

    @property
    def cors_origin_list(self) -> list[str]:
        """Return parsed CORS origins."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
