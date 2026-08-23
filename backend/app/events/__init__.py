"""Contratos dos eventos publicados e consumidos pela aplicacao.

Este pacote e compartilhado entre a API (producer) e o worker (consumer):
os dois lados validam a mesma classe Pydantic, entao um campo renomeado quebra
no teste, nao em producao.
"""

from app.events.schemas import (
    EVENT_PASSWORD_RESET_REQUESTED,
    EventEnvelope,
    PasswordResetRequestedEvent,
    parse_event,
)

__all__ = [
    "EVENT_PASSWORD_RESET_REQUESTED",
    "EventEnvelope",
    "PasswordResetRequestedEvent",
    "parse_event",
]
