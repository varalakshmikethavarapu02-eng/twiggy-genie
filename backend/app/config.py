from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import SecretStr


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    database_url: str = "sqlite:///./twiggy.db"
    secret_key: str
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    average_delivery_speed_kmh: float = 20.0
    min_travel_minutes: int = 5
    simulator_enabled: bool = True
    simulator_tick_seconds: float = 2.0
    simulator_step_seconds: float = 10.0
    mcp_allowed_hosts: str = "127.0.0.1:*,localhost:*,[::1]:*"
    gemini_api_key: SecretStr
    gemini_model: str = "gemini-3.5-flash-lite"
    mcp_base_url: str = "http://127.0.0.1:8000"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
