"""Schemas de contato."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class ContactBase(BaseModel):
    name: str = Field(min_length=1, max_length=150, examples=["Joao Silva"])
    email: EmailStr | None = Field(default=None, examples=["joao@email.com"])
    phone: str | None = Field(default=None, max_length=30, examples=["11999999999"])
    company: str | None = Field(default=None, max_length=150, examples=["Empresa XPTO"])
    notes: str | None = Field(default=None, max_length=5000, examples=["Cliente de teste"])

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("O nome e obrigatorio.")
        return stripped

    @field_validator("phone", "company", "notes", mode="before")
    @classmethod
    def _normalize_optional(cls, value: object) -> object:
        return _blank_to_none(value) if isinstance(value, str) else value

    @field_validator("email", mode="before")
    @classmethod
    def _empty_email_is_none(cls, value: object) -> object:
        return _blank_to_none(value) if isinstance(value, str) else value


class ContactCreate(ContactBase):
    """Payload de criacao (POST)."""


class ContactUpdate(ContactBase):
    """Payload de atualizacao total (PUT) - substitui todos os campos."""


class ContactRead(ContactBase):
    model_config = ConfigDict(from_attributes=True)

    id: int = Field(examples=[1])
    created_by: int = Field(examples=[1])
    created_at: datetime
    updated_at: datetime
