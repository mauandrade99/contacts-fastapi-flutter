"""Schemas dos eventos trafegados pelo Amazon SQS.

Todo evento carrega um envelope comum (`event_type`, `event_version`,
`event_id`, `created_at`, `correlation_id`). O `event_version` permite evoluir
o payload sem quebrar consumidores antigos: quando o formato mudar de forma
incompativel, publica-se a versao 2 e o worker passa a aceitar as duas ate a
fila drenar.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

EVENT_PASSWORD_RESET_REQUESTED = "password_reset_requested"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_event_id() -> str:
    return str(uuid.uuid4())


class EventEnvelope(BaseModel):
    """Campos comuns a qualquer evento da aplicacao."""

    model_config = ConfigDict(extra="forbid")

    event_type: str
    event_version: int = Field(default=1, ge=1)
    # Chave de idempotencia do consumidor: o SQS Standard entrega
    # *at-least-once*, entao a mesma mensagem pode chegar mais de uma vez com
    # o mesmo event_id.
    event_id: str = Field(default_factory=_new_event_id)
    created_at: datetime = Field(default_factory=_utcnow)
    # Permite seguir a operacao no CloudWatch: HTTP -> FastAPI -> SQS -> worker.
    correlation_id: str | None = None


class PasswordResetRequestedEvent(EventEnvelope):
    """Solicitacao de recuperacao de senha, consumida pelo worker de e-mail.

    O codigo em texto puro viaja aqui porque ele precisa chegar ao usuario e o
    banco guarda apenas o HMAC - nao ha de onde o worker o recuperar. A fila
    usa criptografia em repouso (SSE-SQS), retencao curta e IAM restrito.
    Nenhum outro dado sensivel entra no payload: sem senha, sem password_hash,
    sem JWT, sem API Key, sem credencial AWS, sem DATABASE_URL.
    """

    event_type: Literal["password_reset_requested"] = EVENT_PASSWORD_RESET_REQUESTED

    user_id: int
    email: EmailStr
    user_name: str
    reset_code: str
    expires_at: datetime
    expires_in_minutes: int


# Registro usado pelo worker para escolher o schema a partir do `event_type`.
EVENT_SCHEMAS: dict[str, type[EventEnvelope]] = {
    EVENT_PASSWORD_RESET_REQUESTED: PasswordResetRequestedEvent,
}


class UnknownEventTypeError(ValueError):
    """`event_type` sem schema registrado (mensagem de versao futura ou lixo)."""


def parse_event(payload: dict[str, Any]) -> EventEnvelope:
    """Valida o payload bruto contra o schema do seu `event_type`.

    Levanta `UnknownEventTypeError` para tipos desconhecidos e
    `pydantic.ValidationError` para payloads malformados. Nos dois casos o
    worker deixa a mensagem voltar para a fila ate a DLQ recebe-la.
    """
    event_type = payload.get("event_type")
    schema = EVENT_SCHEMAS.get(event_type) if isinstance(event_type, str) else None
    if schema is None:
        raise UnknownEventTypeError(f"event_type nao suportado: {event_type!r}")
    return schema.model_validate(payload)
