from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, SecretStr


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
    gemini_max_retries: int = Field(default=3, ge=0, le=5)
    gemini_retry_initial_delay_seconds: float = Field(default=2.0, gt=0.0, le=30.0)
    gemini_retry_max_delay_seconds: float = Field(default=30.0, gt=0.0, le=60.0)
    gemini_min_call_interval_seconds: float = Field(default=0.0, ge=0.0, le=60.0)
    groq_api_key: SecretStr | None = None
    groq_model: str = "openai/gpt-oss-120b"
    mcp_base_url: str = "http://127.0.0.1:8000"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
