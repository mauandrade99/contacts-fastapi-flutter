"""Configuracao da aplicacao carregada exclusivamente de variaveis de ambiente.

Nenhum segredo e definido em codigo. Em `production` a aplicacao recusa subir
com valores default inseguros, o que evita publicar o container na AWS com a
API Key ou o segredo JWT de exemplo.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

INSECURE_DEFAULT = "change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Aplicacao ---------------------------------------------------------
    app_env: Literal["development", "staging", "production", "test"] = "development"
    app_name: str = "Contacts API"
    app_version: str = "1.0.0"
    api_v1_prefix: str = "/api/v1"
    log_level: str = "INFO"
    log_json: bool = True

    # --- Banco de dados ----------------------------------------------------
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/contacts"
    db_echo: bool = False
    db_pool_size: int = 5
    db_max_overflow: int = 10

    # --- Seguranca ---------------------------------------------------------
    api_key: str = INSECURE_DEFAULT
    jwt_secret_key: str = INSECURE_DEFAULT
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60

    # --- CORS --------------------------------------------------------------
    cors_origins: str = "*"

    # --- Bootstrap do primeiro usuario (somente desenvolvimento) -----------
    admin_name: str = ""
    admin_email: str = ""
    admin_password: str = ""

    @field_validator("log_level")
    @classmethod
    def _upper_log_level(cls, value: str) -> str:
        return value.upper()

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def docs_enabled(self) -> bool:
        """Swagger fica habilitado em qualquer ambiente (requisito do projeto)."""
        return True

    @property
    def cors_origins_list(self) -> list[str]:
        raw = self.cors_origins.strip()
        if raw == "*":
            return ["*"]
        return [origin.strip() for origin in raw.split(",") if origin.strip()]

    @property
    def is_async_driver(self) -> bool:
        return "+asyncpg" in self.database_url or "+psycopg" in self.database_url or "+aiosqlite" in self.database_url

    @property
    def sync_database_url(self) -> str:
        """URL sincrona equivalente (usada por ferramentas offline do Alembic)."""
        return self.database_url.replace("+aiosqlite", "")

    @model_validator(mode="after")
    def _guard_production_secrets(self) -> "Settings":
        if self.is_production:
            insecure = [
                name
                for name, value in (("API_KEY", self.api_key), ("JWT_SECRET_KEY", self.jwt_secret_key))
                if value == INSECURE_DEFAULT or len(value) < 16
            ]
            if insecure:
                raise ValueError(
                    "APP_ENV=production exige valores fortes (>=16 caracteres) para: "
                    + ", ".join(insecure)
                )
            if "*" in self.cors_origins_list:
                raise ValueError("APP_ENV=production nao permite CORS_ORIGINS=*")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings: Settings = get_settings()
