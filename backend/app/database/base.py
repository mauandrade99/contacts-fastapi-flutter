"""Declarative Base e mixins compartilhados pelos modelos."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    """Timestamp atual em UTC (timezone-aware)."""
    return datetime.now(timezone.utc)


def as_utc(value: datetime) -> datetime:
    """Garante um datetime timezone-aware em UTC.

    O PostgreSQL devolve `timestamptz` com fuso; o SQLite usado nos testes
    devolve o mesmo instante sem fuso. Comparar os dois formatos levanta
    TypeError, entao normalizamos na leitura em vez de espalhar `if
    tzinfo is None` pelas regras de negocio.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class Base(DeclarativeBase):
    """Base declarativa da aplicacao."""


class TimestampMixin:
    """`created_at` / `updated_at` sempre em UTC.

    O default e aplicado tanto no Python quanto no servidor: assim inserts
    feitos fora da aplicacao (migrations, scripts SQL) tambem ficam corretos.
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
        nullable=False,
    )
