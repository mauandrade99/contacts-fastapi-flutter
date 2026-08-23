"""Acesso a dados dos tokens de recuperacao. Nenhuma regra de negocio aqui."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.base import utcnow
from app.models.password_reset_token import PasswordResetToken


class PasswordResetRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, token: PasswordResetToken) -> PasswordResetToken:
        self._session.add(token)
        await self._session.commit()
        await self._session.refresh(token)
        return token

    async def get_active_for_user(self, user_id: int) -> PasswordResetToken | None:
        """Token mais recente ainda nao utilizado do usuario.

        A expiracao NAO e filtrada aqui: o service precisa distinguir "expirado"
        de "inexistente" para registrar o motivo no log (a resposta ao cliente
        e a mesma nos dois casos).
        """
        stmt = (
            select(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user_id,
                PasswordResetToken.used_at.is_(None),
            )
            .order_by(PasswordResetToken.created_at.desc(), PasswordResetToken.id.desc())
            .limit(1)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def count_created_since(self, user_id: int, since: datetime) -> int:
        """Quantos tokens o usuario ja pediu na janela - base do rate limiting duravel."""
        stmt = (
            select(func.count())
            .select_from(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user_id,
                PasswordResetToken.created_at >= since,
            )
        )
        result = await self._session.execute(stmt)
        return int(result.scalar_one())

    async def invalidate_active_for_user(self, user_id: int) -> int:
        """Marca todos os tokens ativos do usuario como usados.

        Chamado quando um novo codigo e emitido e quando a senha e alterada:
        em qualquer momento existe no maximo um codigo valido por usuario.
        """
        stmt = (
            update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user_id,
                PasswordResetToken.used_at.is_(None),
            )
            .values(used_at=utcnow(), updated_at=utcnow())
        )
        result = await self._session.execute(stmt)
        await self._session.commit()
        return int(result.rowcount or 0)

    async def register_attempt(self, token: PasswordResetToken) -> PasswordResetToken:
        """Incrementa `attempt_count` e persiste imediatamente.

        O commit acontece antes da comparacao do codigo justamente para que uma
        tentativa errada seja contabilizada mesmo se a requisicao morrer logo
        depois - caso contrario o limite seria contornavel.
        """
        token.attempt_count += 1
        self._session.add(token)
        await self._session.commit()
        await self._session.refresh(token)
        return token

    async def mark_used(self, token: PasswordResetToken) -> PasswordResetToken:
        token.used_at = utcnow()
        self._session.add(token)
        await self._session.commit()
        await self._session.refresh(token)
        return token

    async def purge_expired(self, older_than: timedelta) -> int:
        """Remove tokens antigos (rotina opcional de limpeza)."""
        cutoff = utcnow() - older_than
        stmt = select(PasswordResetToken).where(PasswordResetToken.created_at < cutoff)
        result = await self._session.execute(stmt)
        rows = list(result.scalars())
        for row in rows:
            await self._session.delete(row)
        await self._session.commit()
        return len(rows)
