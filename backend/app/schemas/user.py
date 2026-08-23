"""Schemas de usuario."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserBase(BaseModel):
    name: str = Field(min_length=1, max_length=120, examples=["Mauricio"])
    email: EmailStr = Field(examples=["usuario@teste.com"])


class UserCreate(UserBase):
    # 72 bytes e o limite do bcrypt; validamos aqui para nao truncar em silencio.
    password: str = Field(min_length=8, max_length=72, examples=["SenhaForte123"])


class UserPublic(BaseModel):
    """Representacao segura do usuario (nunca expoe o hash da senha)."""

    model_config = ConfigDict(from_attributes=True)

    id: int = Field(examples=[1])
    name: str = Field(examples=["Mauricio"])
    email: EmailStr = Field(examples=["usuario@teste.com"])


class UserRead(UserPublic):
    active: bool = Field(examples=[True])
    created_at: datetime
    updated_at: datetime
