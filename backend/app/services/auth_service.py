"""Regras de negocio de autenticacao e usuarios."""

from __future__ import annotations

import jwt
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import ConflictError, UnauthorizedError
from app.core.logging import get_logger
from app.core.security import create_access_token, decode_access_token, hash_password, verify_password
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.schemas.auth import LoginRequest, TokenResponse
from app.schemas.user import UserCreate, UserPublic

logger = get_logger(__name__)


class AuthService:
    def __init__(self, session: AsyncSession) -> None:
        self._users = UserRepository(session)

    async def authenticate(self, email: str, password: str) -> User:
        """Valida credenciais. A mensagem de erro nunca revela qual campo falhou."""
        user = await self._users.get_by_email(email)

        if user is None or not verify_password(password, user.password_hash):
            # Log sem senha e sem hash - apenas o e-mail tentado.
            logger.warning("login_failed", extra={"email": email, "reason": "invalid_credentials"})
            raise UnauthorizedError("E-mail ou senha invalidos.", code="invalid_credentials")

        if not user.active:
            logger.warning("login_failed", extra={"email": email, "reason": "inactive_user"})
            raise UnauthorizedError("Usuario inativo.", code="inactive_user")

        return user

    async def login(self, payload: LoginRequest) -> TokenResponse:
        user = await self.authenticate(payload.email, payload.password)

        token, _expires_at = create_access_token(subject=user.email, user_id=user.id)
        logger.info("login_succeeded", extra={"user_id": user.id})

        return TokenResponse(
            access_token=token,
            token_type="bearer",
            expires_in=settings.jwt_expire_minutes * 60,
            user=UserPublic.model_validate(user),
        )

    async def resolve_token(self, token: str) -> User:
        """Valida o JWT e devolve o usuario correspondente."""
        try:
            payload = decode_access_token(token)
        except jwt.ExpiredSignatureError:
            logger.warning("jwt_rejected", extra={"reason": "expired"})
            raise UnauthorizedError("Token expirado.", code="token_expired") from None
        except jwt.PyJWTError:
            logger.warning("jwt_rejected", extra={"reason": "invalid"})
            raise UnauthorizedError("Token invalido.", code="invalid_token") from None

        user_id = payload.get("user_id")
        if not isinstance(user_id, int):
            logger.warning("jwt_rejected", extra={"reason": "missing_user_id"})
            raise UnauthorizedError("Token invalido.", code="invalid_token")

        user = await self._users.get_by_id(user_id)
        if user is None:
            logger.warning("jwt_rejected", extra={"reason": "user_not_found", "user_id": user_id})
            raise UnauthorizedError("Token invalido.", code="invalid_token")
        if not user.active:
            logger.warning("jwt_rejected", extra={"reason": "inactive_user", "user_id": user_id})
            raise UnauthorizedError("Usuario inativo.", code="inactive_user")

        return user

    async def create_user(self, payload: UserCreate) -> User:
        """Cria um usuario (usado pelo script de bootstrap do administrador)."""
        email = payload.email.strip().lower()
        if await self._users.get_by_email(email) is not None:
            raise ConflictError("Ja existe um usuario com este e-mail.", code="email_taken")

        user = User(
            name=payload.name.strip(),
            email=email,
            password_hash=hash_password(payload.password),
            active=True,
        )
        created = await self._users.create(user)
        logger.info("user_created", extra={"user_id": created.id})
        return created
