"""Endpoints de autenticacao."""

from __future__ import annotations

from fastapi import APIRouter, status

from app.core.dependencies import (
    AuthServiceDep,
    ClientIpDep,
    CurrentUser,
    PasswordResetServiceDep,
)
from app.schemas.auth import (
    FORGOT_PASSWORD_NEUTRAL_MESSAGE,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    LoginRequest,
    ResetPasswordRequest,
    ResetPasswordResponse,
    TokenResponse,
)
from app.schemas.common import ErrorResponse
from app.schemas.user import UserRead

router = APIRouter(prefix="/auth", tags=["Autenticacao"])


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Autentica o usuario e devolve o JWT",
    responses={
        401: {"model": ErrorResponse, "description": "API Key ou credenciais invalidas"},
        422: {"model": ErrorResponse, "description": "Payload invalido"},
    },
)
async def login(payload: LoginRequest, auth_service: AuthServiceDep) -> TokenResponse:
    """Exige apenas a API Key (o JWT ainda nao existe neste ponto do fluxo)."""
    return await auth_service.login(payload)


@router.get(
    "/me",
    response_model=UserRead,
    summary="Dados do usuario autenticado",
    responses={401: {"model": ErrorResponse, "description": "API Key ou JWT invalido"}},
)
async def me(current_user: CurrentUser) -> UserRead:
    return UserRead.model_validate(current_user)


@router.post(
    "/forgot-password",
    response_model=ForgotPasswordResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Solicita o codigo de recuperacao de senha",
    description=(
        "Exige apenas a API Key - o usuario justamente perdeu o acesso e nao tem JWT. "
        "A resposta e **sempre a mesma** para e-mail cadastrado e nao cadastrado, "
        "para impedir enumeracao de usuarios. "
        "O envio do e-mail e assincrono: a API grava o hash do codigo no banco e "
        "publica um evento no Amazon SQS; um worker separado consome a fila e envia "
        "pelo Amazon SES. O `202` reflete isso - a solicitacao foi aceita, o e-mail "
        "ainda esta a caminho."
    ),
    responses={
        401: {"model": ErrorResponse, "description": "API Key invalida"},
        429: {"model": ErrorResponse, "description": "Limite de solicitacoes excedido"},
        422: {"model": ErrorResponse, "description": "Payload invalido"},
    },
)
async def forgot_password(
    payload: ForgotPasswordRequest,
    service: PasswordResetServiceDep,
    client_ip: ClientIpDep,
) -> ForgotPasswordResponse:
    await service.request_reset(payload, client_ip=client_ip)
    return ForgotPasswordResponse(message=FORGOT_PASSWORD_NEUTRAL_MESSAGE)


@router.post(
    "/reset-password",
    response_model=ResetPasswordResponse,
    status_code=status.HTTP_200_OK,
    summary="Redefine a senha usando o codigo recebido por e-mail",
    description=(
        "Nao exige JWT: a autorizacao vem da API Key somada ao codigo de "
        "recuperacao, que so o dono da caixa de entrada possui. "
        "Codigo errado, expirado, ja utilizado ou com tentativas esgotadas "
        "devolvem exatamente o mesmo erro."
    ),
    responses={
        400: {"model": ErrorResponse, "description": "Codigo invalido ou expirado"},
        401: {"model": ErrorResponse, "description": "API Key invalida"},
        422: {"model": ErrorResponse, "description": "Payload invalido"},
    },
)
async def reset_password(
    payload: ResetPasswordRequest, service: PasswordResetServiceDep
) -> ResetPasswordResponse:
    await service.reset_password(payload)
    return ResetPasswordResponse(message="Senha alterada com sucesso.")
