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
    # Qual processo esta subindo. A mesma imagem serve os dois, mas eles nao
    # precisam das mesmas credenciais: o worker nunca assina JWT nem valida a
    # API Key, entao exigir esses segredos dele seria dar acesso ao que ele nao
    # usa - o oposto de least privilege.
    app_role: Literal["api", "worker"] = "api"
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

    # --- AWS ---------------------------------------------------------------
    # Nenhuma credencial aqui: o boto3 resolve sozinho (profile local no
    # desenvolvimento, IAM Task Role no ECS). Ver docs/aws-async-password-recovery.md.
    aws_region: str = "us-east-2"

    # --- Amazon SQS (fila de e-mails) --------------------------------------
    sqs_email_queue_url: str = ""
    # Tempo de long polling do worker (0 = short polling, desperdica chamadas).
    sqs_wait_time_seconds: int = 20
    sqs_max_messages_per_poll: int = 10
    # Deve acomodar o pior caso de envio via SES. Justificativa na documentacao.
    sqs_visibility_timeout_seconds: int = 60

    # --- Amazon SES --------------------------------------------------------
    ses_sender_email: str = ""
    ses_sender_name: str = "Contatos"

    # --- Recuperacao de senha ----------------------------------------------
    password_reset_expire_minutes: int = 15
    password_reset_max_attempts: int = 5
    password_reset_code_length: int = 6
    # Janela e limites do rate limiting do endpoint forgot-password.
    password_reset_rate_limit_window_minutes: int = 15
    password_reset_max_requests_per_email: int = 3
    password_reset_max_requests_per_ip: int = 10

    # --- Bootstrap do primeiro usuario (somente desenvolvimento) -----------
    admin_name: str = ""
    admin_email: str = ""
    admin_password: str = ""

    @field_validator("log_level")
    @classmethod
    def _upper_log_level(cls, value: str) -> str:
        return value.upper()

    @property
    def password_reset_pepper(self) -> str:
        """Chave usada no HMAC do codigo de recuperacao.

        Reaproveita o segredo do JWT: e um valor que ja existe, ja e forte e ja
        vive no Secrets Manager. Um codigo de 6 digitos tem apenas 1e6
        possibilidades - um SHA-256 puro seria trivial de quebrar por forca
        bruta se o banco vazasse. Com HMAC o atacante tambem precisa do pepper,
        que nao esta no banco.
        """
        return self.jwt_secret_key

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

    @property
    def is_api(self) -> bool:
        return self.app_role == "api"

    @model_validator(mode="after")
    def _guard_production_secrets(self) -> "Settings":
        if self.is_production and self.is_api:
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
