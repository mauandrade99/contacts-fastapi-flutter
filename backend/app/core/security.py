"""Primitivas de seguranca: hash de senha (bcrypt) e emissao/validacao de JWT."""

from __future__ import annotations

import hashlib
import hmac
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


# ---------------------------------------------------------------------------
# Recuperacao de senha
# ---------------------------------------------------------------------------


def generate_reset_code(length: int | None = None) -> str:
    """Gera o codigo numerico de recuperacao.

    Usa `secrets` (CSPRNG do sistema operacional), nunca `random` - este ultimo
    e um Mersenne Twister prevesivel a partir de algumas saidas observadas.

    Escolhemos um codigo numerico curto em vez de um link com token longo
    porque o app Flutter digita o valor em uma tela de reset; um deep link
    exigiria configuracao de esquema/universal link em cada plataforma sem
    ganho real de seguranca para o MVP. A entropia menor e compensada por
    expiracao curta, limite de tentativas e rate limiting.
    """
    size = length if length is not None else settings.password_reset_code_length
    # randbelow evita o vies de modulo que "randint % 10" introduziria.
    return "".join(str(secrets.randbelow(10)) for _ in range(size))


def hash_reset_code(code: str, *, user_id: int) -> str:
    """HMAC-SHA256 do codigo, com pepper do servidor e vinculado ao usuario.

    Um SHA-256 puro de um codigo de 6 digitos seria quebrado por forca bruta em
    milissegundos caso o banco vazasse (sao apenas 1e6 hipoteses). O HMAC exige
    tambem o pepper, que vive no Secrets Manager e nunca no banco. Incluir o
    `user_id` na mensagem impede que um hash valido de um usuario sirva para
    outro.
    """
    message = f"{user_id}:{code}".encode("utf-8")
    key = settings.password_reset_pepper.encode("utf-8")
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def verify_reset_code(code: str, token_hash: str, *, user_id: int) -> bool:
    """Compara o codigo informado com o hash armazenado, em tempo constante."""
    return hmac.compare_digest(hash_reset_code(code, user_id=user_id), token_hash)
