"""Schemas de autenticacao."""

from __future__ import annotations

from pydantic import BaseModel, EmailStr, Field

from app.schemas.user import UserPublic

# Mensagem deliberadamente neutra: a mesma resposta e devolvida para e-mail
# cadastrado e nao cadastrado, para impedir enumeracao de usuarios (item 12).
FORGOT_PASSWORD_NEUTRAL_MESSAGE = (
    "Se o e-mail estiver cadastrado, enviaremos as instrucoes para recuperacao da senha."
)


class LoginRequest(BaseModel):
    email: EmailStr = Field(examples=["usuario@teste.com"])
    password: str = Field(min_length=1, max_length=72, examples=["SenhaForte123"])


class TokenResponse(BaseModel):
    access_token: str = Field(examples=["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."])
    token_type: str = Field(default="bearer", examples=["bearer"])
    expires_in: int = Field(description="Validade do token em segundos", examples=[3600])
    user: UserPublic


class ForgotPasswordRequest(BaseModel):
    email: EmailStr = Field(examples=["usuario@teste.com"])


class ForgotPasswordResponse(BaseModel):
    message: str = Field(examples=[FORGOT_PASSWORD_NEUTRAL_MESSAGE])


class ResetPasswordRequest(BaseModel):
    email: EmailStr = Field(examples=["usuario@teste.com"])
    code: str = Field(
        min_length=4,
        max_length=12,
        description="Codigo numerico recebido por e-mail.",
        examples=["483921"],
    )
    # Mesma politica do cadastro (`UserCreate`): minimo 8, maximo 72 bytes do
    # bcrypt. Nao existe uma segunda politica de senha na aplicacao.
    new_password: str = Field(min_length=8, max_length=72, examples=["NovaSenhaSegura1"])


class ResetPasswordResponse(BaseModel):
    message: str = Field(examples=["Senha alterada com sucesso."])
