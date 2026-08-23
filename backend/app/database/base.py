"""Declarative Base e mixins compartilhados pelos modelos."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    """Timestamp atual em UTC (timezone-aware)."""
    return datetime.now(timezone.utc)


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
