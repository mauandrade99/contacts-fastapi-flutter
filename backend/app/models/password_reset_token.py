"""Token de recuperacao de senha.

A tabela guarda apenas o HMAC do codigo enviado ao usuario - nunca o codigo em
si. Ver `app.core.security.hash_reset_code`.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:  # pragma: no cover
    from app.models.user import User


class PasswordResetToken(Base, TimestampMixin):
    __tablename__ = "password_reset_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # HMAC-SHA256 em hexadecimal (64 caracteres). Nunca o codigo em texto puro.
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )

    user: Mapped["User"] = relationship(back_populates="password_reset_tokens", lazy="noload")

    def __repr__(self) -> str:  # pragma: no cover - apoio a depuracao
        return f"<PasswordResetToken id={self.id} user_id={self.user_id} used={self.used_at is not None}>"
