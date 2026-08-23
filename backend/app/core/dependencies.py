"""Dependencies compartilhadas (injecao de dependencia do FastAPI).

Camadas de protecao:
  1. `require_api_key`  -> valida o header `X-API-Key` (identifica o cliente da API)
  2. `get_current_user` -> valida o `Authorization: Bearer <JWT>` (autentica o usuario)

Endpoints protegidos exigem as duas. O login exige apenas a API Key.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Security
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import UnauthorizedError
from app.core.logging import get_logger
from app.core.security import constant_time_compare
from app.database.database import get_session
from app.models.user import User
from app.services.auth_service import AuthService
from app.services.contact_service import ContactService

logger = get_logger(__name__)

API_KEY_HEADER_NAME = "X-API-Key"

api_key_scheme = APIKeyHeader(
    name=API_KEY_HEADER_NAME,
    auto_error=False,
    scheme_name="ApiKeyAuth",
    description="Chave da aplicacao configurada em `API_KEY`.",
)

bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="BearerAuth",
    description="JWT obtido em `POST /api/v1/auth/login`.",
)

SessionDep = Annotated[AsyncSession, Depends(get_session)]


async def require_api_key(
    api_key: Annotated[str | None, Security(api_key_scheme)] = None,
) -> None:
    """Valida a API Key da aplicacao. O valor nunca e registrado em log."""
    if not api_key or not constant_time_compare(api_key, settings.api_key):
        logger.warning(
            "api_key_rejected",
            extra={"reason": "missing" if not api_key else "invalid"},
        )
        raise UnauthorizedError(
            f"Header {API_KEY_HEADER_NAME} ausente ou invalido.", code="invalid_api_key"
        )


ApiKeyDep = Depends(require_api_key)


def get_auth_service(session: SessionDep) -> AuthService:
    return AuthService(session)


def get_contact_service(session: SessionDep) -> ContactService:
    return ContactService(session)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
ContactServiceDep = Annotated[ContactService, Depends(get_contact_service)]


async def get_current_user(
    auth_service: AuthServiceDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Security(bearer_scheme)] = None,
) -> User:
    """Resolve o usuario autenticado a partir do JWT."""
    if credentials is None or not credentials.credentials:
        logger.warning("jwt_rejected", extra={"reason": "missing"})
        raise UnauthorizedError("Token de acesso ausente.", code="missing_token")

    if credentials.scheme.lower() != "bearer":
        logger.warning("jwt_rejected", extra={"reason": "wrong_scheme"})
        raise UnauthorizedError("Esquema de autenticacao invalido.", code="invalid_token")

    return await auth_service.resolve_token(credentials.credentials)


CurrentUser = Annotated[User, Depends(get_current_user)]
