"""Autenticacao: login, API Key e JWT."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.models.user import User
from tests.conftest import API_KEY, USER_EMAIL, USER_PASSWORD


async def test_login_with_valid_credentials_returns_token_and_user(
    client: AsyncClient, user: User
) -> None:
    response = await client.post(
        "/api/v1/auth/login",
        headers={"X-API-Key": API_KEY},
        json={"email": USER_EMAIL, "password": USER_PASSWORD},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["user"] == {"id": user.id, "name": user.name, "email": user.email}
    assert "password" not in response.text and "password_hash" not in response.text

    claims = jwt.decode(
        body["access_token"], settings.jwt_secret_key, algorithms=[settings.jwt_algorithm]
    )
    assert claims["sub"] == USER_EMAIL
    assert claims["user_id"] == user.id
    assert "exp" in claims


@pytest.mark.parametrize(
    "payload",
    [
        {"email": USER_EMAIL, "password": "senha-errada"},
        {"email": "inexistente@teste.com", "password": USER_PASSWORD},
    ],
    ids=["senha_incorreta", "usuario_inexistente"],
)
async def test_login_with_invalid_credentials_returns_401(
    client: AsyncClient, user: User, payload: dict[str, str]
) -> None:
    response = await client.post(
        "/api/v1/auth/login", headers={"X-API-Key": API_KEY}, json=payload
    )

    assert response.status_code == 401
    assert response.json()["code"] == "invalid_credentials"


async def test_login_with_malformed_email_returns_422(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/login",
        headers={"X-API-Key": API_KEY},
        json={"email": "nao-e-email", "password": "qualquer"},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


async def test_login_of_inactive_user_returns_401(
    client: AsyncClient, db_session, user: User
) -> None:
    user.active = False
    db_session.add(user)
    await db_session.commit()

    response = await client.post(
        "/api/v1/auth/login",
        headers={"X-API-Key": API_KEY},
        json={"email": USER_EMAIL, "password": USER_PASSWORD},
    )

    assert response.status_code == 401
    assert response.json()["code"] == "inactive_user"


@pytest.mark.parametrize(
    "headers",
    [{}, {"X-API-Key": "chave-errada"}],
    ids=["api_key_ausente", "api_key_invalida"],
)
async def test_login_without_valid_api_key_returns_401(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    response = await client.post(
        "/api/v1/auth/login",
        headers=headers,
        json={"email": USER_EMAIL, "password": USER_PASSWORD},
    )

    assert response.status_code == 401
    assert response.json()["code"] == "invalid_api_key"


async def test_protected_endpoint_without_api_key_returns_401(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    headers = {"Authorization": auth_headers["Authorization"]}

    response = await client.get("/api/v1/contacts", headers=headers)

    assert response.status_code == 401
    assert response.json()["code"] == "invalid_api_key"


async def test_protected_endpoint_without_jwt_returns_401(client: AsyncClient) -> None:
    response = await client.get("/api/v1/contacts", headers={"X-API-Key": API_KEY})

    assert response.status_code == 401
    assert response.json()["code"] == "missing_token"


async def test_protected_endpoint_with_malformed_jwt_returns_401(client: AsyncClient) -> None:
    response = await client.get(
        "/api/v1/contacts",
        headers={"X-API-Key": API_KEY, "Authorization": "Bearer token.invalido.aqui"},
    )

    assert response.status_code == 401
    assert response.json()["code"] == "invalid_token"


async def test_protected_endpoint_with_expired_jwt_returns_401(
    client: AsyncClient, user: User
) -> None:
    expired = jwt.encode(
        {
            "sub": user.email,
            "user_id": user.id,
            "exp": int((datetime.now(timezone.utc) - timedelta(minutes=5)).timestamp()),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )

    response = await client.get(
        "/api/v1/contacts",
        headers={"X-API-Key": API_KEY, "Authorization": f"Bearer {expired}"},
    )

    assert response.status_code == 401
    assert response.json()["code"] == "token_expired"


async def test_jwt_signed_with_another_secret_is_rejected(
    client: AsyncClient, user: User
) -> None:
    forged = jwt.encode(
        {
            "sub": user.email,
            "user_id": user.id,
            "exp": int((datetime.now(timezone.utc) + timedelta(minutes=5)).timestamp()),
        },
        "outro-segredo-qualquer",
        algorithm="HS256",
    )

    response = await client.get(
        "/api/v1/contacts",
        headers={"X-API-Key": API_KEY, "Authorization": f"Bearer {forged}"},
    )

    assert response.status_code == 401
    assert response.json()["code"] == "invalid_token"


async def test_me_returns_authenticated_user(
    client: AsyncClient, auth_headers: dict[str, str], user: User
) -> None:
    response = await client.get("/api/v1/auth/me", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["email"] == user.email
    assert "password_hash" not in body
