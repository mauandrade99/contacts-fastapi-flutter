"""Primitivas de seguranca: hash de senha (bcrypt) e emissao/validacao de JWT."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt

from app.core.config import settings

# bcrypt opera sobre no maximo 72 bytes; senhas maiores sao rejeitadas no schema.
BCRYPT_MAX_BYTES = 72


def hash_password(password: str) -> str:
    """Gera o hash bcrypt (com salt aleatorio) da senha em texto puro."""
    password_bytes = password.encode("utf-8")[:BCRYPT_MAX_BYTES]
    return bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Compara a senha informada com o hash armazenado, sem levantar excecao."""
    try:
        return bcrypt.checkpw(
            password.encode("utf-8")[:BCRYPT_MAX_BYTES],
            password_hash.encode("utf-8"),
        )
    except (ValueError, TypeError):
        return False


def constant_time_compare(a: str, b: str) -> bool:
    """Comparacao resistente a timing attacks (usada pela API Key)."""
    return secrets.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def create_access_token(
    *,
    subject: str,
    user_id: int,
    expires_minutes: int | None = None,
    extra_claims: dict[str, Any] | None = None,
) -> tuple[str, datetime]:
    """Cria o JWT de acesso.

    Claims minimos: ``sub`` (email), ``user_id``, ``exp``. Tambem incluimos
    ``iat`` e ``type`` para facilitar auditoria e futuras extensoes.
    Retorna o token e o instante de expiracao (UTC).
    """
    minutes = expires_minutes if expires_minutes is not None else settings.jwt_expire_minutes
    issued_at = datetime.now(timezone.utc)
    expires_at = issued_at + timedelta(minutes=minutes)

    payload: dict[str, Any] = {
        "sub": subject,
        "user_id": user_id,
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        "type": "access",
    }
    if extra_claims:
        payload.update(extra_claims)

    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, expires_at


def decode_access_token(token: str) -> dict[str, Any]:
    """Decodifica e valida o JWT. Levanta ``jwt.PyJWTError`` quando invalido."""
    return jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
        options={"require": ["exp", "sub"]},
    )
