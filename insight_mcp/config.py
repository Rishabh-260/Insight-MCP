import os
from functools import lru_cache

from dotenv import dotenv_values
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8-sig", extra="ignore"
    )

    database_url: SecretStr = SecretStr(
        "postgresql://insight_reader:insight_reader@127.0.0.1:5432/insight"
    )
    data_schema: str = Field(default="analytics", pattern=r"^[a-z_][a-z0-9_]{0,62}$")
    demo_mode: bool = True
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-3.1-flash-lite"
    mcp_url: str = "http://127.0.0.1:8000/mcp"
    max_rows: int = Field(default=250, ge=1, le=1000)
    statement_timeout_ms: int = Field(default=5000, ge=100, le=30000)

    @model_validator(mode="after")
    def validate_mode(self) -> "Settings":
        if self.data_schema.startswith("pg_") or self.data_schema in {
            "information_schema",
            "public",
        }:
            raise ValueError("DATA_SCHEMA must name a dedicated analytics schema.")
        if not self.demo_mode and not self.gemini_api_key.get_secret_value().strip():
            raise ValueError("Set GEMINI_API_KEY when DEMO_MODE=false.")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


def get_api_url() -> str:
    value = os.getenv("API_URL") or dotenv_values(".env", encoding="utf-8-sig").get("API_URL")
    return (value or "http://127.0.0.1:8000").rstrip("/")
