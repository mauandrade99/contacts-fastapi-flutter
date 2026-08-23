"""Endpoints de autenticacao."""

from __future__ import annotations

from fastapi import APIRouter, status

from app.core.dependencies import AuthServiceDep, CurrentUser
from app.schemas.auth import LoginRequest, TokenResponse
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
