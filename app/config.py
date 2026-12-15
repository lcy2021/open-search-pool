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
    default_daily_limit: int = 1000
    default_rate_limit_per_minute: int = 60
    request_timeout_seconds: float = 20.0
    rate_limit_cooldown_seconds: int = 300
    quota_cooldown_seconds: int = 3600
    auth_failure_cooldown_seconds: int = 86400
    max_retries_per_provider: int = 0
    cache_ttl_seconds: int = 300
    cache_max_items: int = 1000
    log_level: str = "INFO"

    def keys_for(self, provider: str) -> list[str]:
        raw = self.tavily_api_keys if provider == "tavily" else self.brave_api_keys
        return list(dict.fromkeys(key.strip() for key in raw.split(",") if key.strip()))


settings = Settings()
