"""Schemas de autenticacao."""

from __future__ import annotations

from pydantic import BaseModel, EmailStr, Field

from app.schemas.user import UserPublic


class LoginRequest(BaseModel):
    email: EmailStr = Field(examples=["usuario@teste.com"])
    password: str = Field(min_length=1, max_length=72, examples=["SenhaForte123"])


class TokenResponse(BaseModel):
    access_token: str = Field(examples=["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."])
    token_type: str = Field(default="bearer", examples=["bearer"])
    expires_in: int = Field(description="Validade do token em segundos", examples=[3600])
    user: UserPublic
