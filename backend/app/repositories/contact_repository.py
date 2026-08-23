"""Acesso a dados de contatos (busca, paginacao e CRUD)."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.contact import Contact


class ContactRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def _search_filters(search: str | None) -> list[ColumnElement[bool]]:
        """Filtro case-insensitive sobre name, email, company e phone."""
        if not search or not search.strip():
            return []
        pattern = f"%{search.strip()}%"
        return [
            or_(
                Contact.name.ilike(pattern),
                Contact.email.ilike(pattern),
                Contact.company.ilike(pattern),
                Contact.phone.ilike(pattern),
            )
        ]

    async def list_paginated(
        self, *, page: int, page_size: int, search: str | None = None
    ) -> tuple[Sequence[Contact], int]:
        filters = self._search_filters(search)

        total_stmt = select(func.count(Contact.id)).where(*filters)
        total = int((await self._session.execute(total_stmt)).scalar_one())

        stmt = (
            select(Contact)
            .where(*filters)
            .order_by(Contact.name.asc(), Contact.id.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = (await self._session.execute(stmt)).unique().scalars().all()
        return items, total

    async def get_by_id(self, contact_id: int) -> Contact | None:
        return await self._session.get(Contact, contact_id)

    async def create(self, contact: Contact) -> Contact:
        self._session.add(contact)
        await self._session.commit()
        await self._session.refresh(contact)
        return contact

    async def update(self, contact: Contact) -> Contact:
        await self._session.commit()
        await self._session.refresh(contact)
        return contact

    async def delete(self, contact: Contact) -> None:
        await self._session.delete(contact)
        await self._session.commit()
