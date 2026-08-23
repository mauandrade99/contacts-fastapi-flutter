"""Configuracao dos testes.

As variaveis de ambiente sao definidas ANTES de importar a aplicacao, para que
o `Settings` seja construido apontando para um SQLite em memoria. Assim a
suite roda sem depender de um PostgreSQL no ambiente de CI, mas exercita o
mesmo codigo (SQLAlchemy 2 async) usado em producao.
"""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator

os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["API_KEY"] = "test-api-key"
os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-with-enough-entropy"
os.environ["JWT_ALGORITHM"] = "HS256"
os.environ["JWT_EXPIRE_MINUTES"] = "60"
os.environ["CORS_ORIGINS"] = "*"
os.environ["LOG_LEVEL"] = "CRITICAL"
os.environ["LOG_JSON"] = "false"
os.environ["ADMIN_NAME"] = ""
os.environ["ADMIN_EMAIL"] = ""
os.environ["ADMIN_PASSWORD"] = ""

import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.core.security import hash_password  # noqa: E402
from app.database.base import Base  # noqa: E402
from app.database.database import get_session  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Contact, User  # noqa: E402,F401

API_KEY = "test-api-key"
USER_EMAIL = "usuario@teste.com"
USER_PASSWORD = "SenhaForte123"


@pytest.fixture
async def session_factory() -> AsyncGenerator[async_sessionmaker[AsyncSession], None]:
    """Engine SQLite em memoria, compartilhada por todas as conexoes do teste."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def db_session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[AsyncSession, None]:
    async with session_factory() as session:
        yield session


@pytest.fixture
async def client(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[AsyncClient, None]:
    async def _override_get_session() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = _override_get_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as http_client:
        yield http_client
    app.dependency_overrides.clear()


@pytest.fixture
async def user(db_session: AsyncSession) -> User:
    created = User(
        name="Mauricio",
        email=USER_EMAIL,
        password_hash=hash_password(USER_PASSWORD),
        active=True,
    )
    db_session.add(created)
    await db_session.commit()
    await db_session.refresh(created)
    return created


@pytest.fixture
def api_key_headers() -> dict[str, str]:
    return {"X-API-Key": API_KEY}


@pytest.fixture
async def auth_headers(client: AsyncClient, user: User) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/login",
        headers={"X-API-Key": API_KEY},
        json={"email": USER_EMAIL, "password": USER_PASSWORD},
    )
    assert response.status_code == 200, response.text
    token = response.json()["access_token"]
    return {"X-API-Key": API_KEY, "Authorization": f"Bearer {token}"}
