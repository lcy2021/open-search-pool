from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Open Search Pool"
    environment: str = "development"
    host: str = "0.0.0.0"
    port: int = 8000
    database_url: str = "postgresql://search_pool:search_pool@postgres:5432/search_pool"
    redis_url: str = "redis://redis:6379/0"
    tavily_api_keys: str = ""
    brave_api_keys: str = ""
    ddgs_enabled: bool = True
    searxng_base_url: str = ""
    admin_username: str = ""
    admin_password: str = ""
    admin_secret_key: str = ""
    admin_api_token: str = ""
    require_api_key: bool = True
    default_daily_limit: int = Field(default=1000, ge=0)
    default_rate_limit_per_minute: int = Field(default=60, ge=0)
    request_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    rate_limit_cooldown_seconds: int = Field(default=300, ge=1)
    quota_cooldown_seconds: int = Field(default=3600, ge=1)
    auth_failure_cooldown_seconds: int = Field(default=86400, ge=1)
    max_retries_per_provider: int = Field(default=0, ge=0)
    cache_ttl_seconds: int = Field(default=300, ge=0)
    cache_max_items: int = Field(default=1000, ge=0)
    request_log_retention_days: int = Field(default=30, ge=1, le=3650)
    log_level: str = "INFO"

    def keys_for(self, provider: str) -> list[str]:
        raw = self.tavily_api_keys if provider == "tavily" else self.brave_api_keys
        return list(dict.fromkeys(key.strip() for key in raw.split(",") if key.strip()))


settings = Settings()
