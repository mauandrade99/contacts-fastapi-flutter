"""Construcao dos clientes boto3.

NENHUMA credencial e informada aqui, de proposito. O boto3 resolve a cadeia
padrao sozinho:

    local  -> variaveis de ambiente / `~/.aws/credentials` (profile do dev)
    ECS    -> IAM Task Role, via endpoint de credenciais do container

E por isso que o mesmo codigo roda nos dois lugares sem `AWS_ACCESS_KEY_ID`
em lugar nenhum do repositorio.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import boto3
from botocore.config import Config

from app.core.config import settings


def _botocore_config() -> Config:
    return Config(
        region_name=settings.aws_region,
        retries={
            # "standard" tambem repete throttling (importante no SES sandbox,
            # cuja taxa maxima e de 1 mensagem por segundo).
            "max_attempts": 3,
            "mode": "standard",
        },
        connect_timeout=5,
        read_timeout=15,
        # Identifica a origem das chamadas no CloudTrail.
        user_agent_extra=f"contacts/{settings.app_version}",
    )


@lru_cache
def get_sqs_client() -> Any:
    """Cliente SQS reaproveitado pelo processo (a criacao e cara)."""
    return boto3.client("sqs", config=_botocore_config())


@lru_cache
def get_ses_client() -> Any:
    """Cliente SES v2 reaproveitado pelo processo."""
    return boto3.client("sesv2", config=_botocore_config())


def reset_clients() -> None:
    """Descarta os clientes cacheados (usado pelos testes)."""
    get_sqs_client.cache_clear()
    get_ses_client.cache_clear()
