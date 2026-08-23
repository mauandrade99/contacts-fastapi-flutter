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


# Tempo maximo de uma chamada AWS comum (SES). O SQS precisa de mais - ver
# `_sqs_read_timeout`.
DEFAULT_READ_TIMEOUT_SECONDS = 15

# Folga sobre o long polling: cobre latencia de rede e o handshake TLS.
SQS_READ_TIMEOUT_MARGIN_SECONDS = 10


def _botocore_config(read_timeout: int = DEFAULT_READ_TIMEOUT_SECONDS) -> Config:
    return Config(
        region_name=settings.aws_region,
        retries={
            # "standard" tambem repete throttling (importante no SES sandbox,
            # cuja taxa maxima e de 1 mensagem por segundo).
            "max_attempts": 3,
            "mode": "standard",
        },
        connect_timeout=5,
        read_timeout=read_timeout,
        # Identifica a origem das chamadas no CloudTrail.
        user_agent_extra=f"contacts/{settings.app_version}",
    )


def _sqs_read_timeout() -> int:
    """Read timeout do SQS, sempre maior que o tempo de long polling.

    Com `WaitTimeSeconds=20` o SQS segura a conexao aberta por ate 20 segundos
    esperando uma mensagem chegar. Um read timeout menor que isso faz TODA
    chamada a uma fila vazia estourar - o worker nunca receberia nada, apenas
    registraria ReadTimeoutError a cada poll.
    """
    return max(
        DEFAULT_READ_TIMEOUT_SECONDS,
        settings.sqs_wait_time_seconds + SQS_READ_TIMEOUT_MARGIN_SECONDS,
    )


@lru_cache
def get_sqs_client() -> Any:
    """Cliente SQS reaproveitado pelo processo (a criacao e cara)."""
    return boto3.client("sqs", config=_botocore_config(_sqs_read_timeout()))


@lru_cache
def get_ses_client() -> Any:
    """Cliente SES v2 reaproveitado pelo processo."""
    return boto3.client("sesv2", config=_botocore_config())


def reset_clients() -> None:
    """Descarta os clientes cacheados (usado pelos testes)."""
    get_sqs_client.cache_clear()
    get_ses_client.cache_clear()
