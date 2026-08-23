"""Regras de negocio de contatos."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.logging import get_logger
from app.models.contact import Contact
from app.models.user import User
from app.repositories.contact_repository import ContactRepository
from app.schemas.common import Page
from app.schemas.contact import ContactCreate, ContactRead, ContactUpdate

logger = get_logger(__name__)


class ContactService:
    def __init__(self, session: AsyncSession) -> None:
        self._contacts = ContactRepository(session)

    async def list_contacts(
        self, *, page: int, page_size: int, search: str | None = None
    ) -> Page[ContactRead]:
        items, total = await self._contacts.list_paginated(
            page=page, page_size=page_size, search=search
        )
        return Page.create(
            items=[ContactRead.model_validate(item) for item in items],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get_contact(self, contact_id: int) -> ContactRead:
        contact = await self._get_or_404(contact_id)
        return ContactRead.model_validate(contact)

    async def create_contact(self, payload: ContactCreate, current_user: User) -> ContactRead:
        contact = Contact(
            name=payload.name,
            email=str(payload.email) if payload.email else None,
            phone=payload.phone,
            company=payload.company,
            notes=payload.notes,
            created_by=current_user.id,
        )
        created = await self._contacts.create(contact)
        logger.info("contact_created", extra={"contact_id": created.id, "user_id": current_user.id})
        return ContactRead.model_validate(created)

    async def update_contact(
        self, contact_id: int, payload: ContactUpdate, current_user: User
    ) -> ContactRead:
        contact = await self._get_or_404(contact_id)

        contact.name = payload.name
        contact.email = str(payload.email) if payload.email else None
        contact.phone = payload.phone
        contact.company = payload.company
        contact.notes = payload.notes

        updated = await self._contacts.update(contact)
        logger.info("contact_updated", extra={"contact_id": contact_id, "user_id": current_user.id})
        return ContactRead.model_validate(updated)

    async def delete_contact(self, contact_id: int, current_user: User) -> None:
        contact = await self._get_or_404(contact_id)
        await self._contacts.delete(contact)
        logger.info("contact_deleted", extra={"contact_id": contact_id, "user_id": current_user.id})

    async def _get_or_404(self, contact_id: int) -> Contact:
        contact = await self._contacts.get_by_id(contact_id)
        if contact is None:
            raise NotFoundError("Contato nao encontrado.", code="contact_not_found")
        return contact
