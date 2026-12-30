from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = ""
    database_url_direct: str = ""
    groq_api_key: str = ""
    openai_api_key: str = ""

    # Fetch-path behavior
    cache_ttl_seconds: int = 300  # backstop TTL; pull/retract also does active invalidation
    max_facts_per_fetch: int = 10


@lru_cache
def get_settings() -> Settings:
    return Settings()
