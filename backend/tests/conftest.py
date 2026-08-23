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
# Integracoes AWS: os testes usam dubles (ver a fixture `fake_queue` e o
# FakeSesClient de tests/test_worker.py). Nenhuma chamada real acontece na suite.
os.environ["AWS_REGION"] = "us-east-2"
os.environ["SQS_EMAIL_QUEUE_URL"] = (
    "https://sqs.us-east-2.amazonaws.com/000000000000/contacts-email-queue-test"
)
os.environ["SES_SENDER_EMAIL"] = "no-reply@teste.local"
os.environ["PASSWORD_RESET_EXPIRE_MINUTES"] = "15"
os.environ["PASSWORD_RESET_MAX_ATTEMPTS"] = "5"
# Credenciais falsas: se algum teste tentar falar com a AWS de verdade, o
# boto3 falha de imediato em vez de usar o profile do desenvolvedor.
os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-2")

import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.core.dependencies import (  # noqa: E402
    SessionDep,
    get_password_reset_service,
)
from app.core.rate_limit import password_reset_rate_limiter  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.database.base import Base  # noqa: E402
from app.database.database import get_session  # noqa: E402
from app.events.schemas import EventEnvelope  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Contact, PasswordResetToken, User  # noqa: E402,F401
from app.services.password_reset_service import PasswordResetService  # noqa: E402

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


class FakeSqsClient:
    """Duble do `SqsClient`: guarda os eventos publicados em memoria.

    Mantem a mesma interface usada pelo service (`publish_event_async`), entao
    o teste exercita o caminho real ate a borda da AWS - so o boto3 fica de
    fora.
    """

    queue_url = "https://sqs.test/contacts-email-queue"

    def __init__(self) -> None:
        self.published: list[EventEnvelope] = []
        self.fail_with: Exception | None = None

    def publish_event(self, event: EventEnvelope) -> str:
        if self.fail_with is not None:
            raise self.fail_with
        self.published.append(event)
        return f"fake-message-{len(self.published)}"

    async def publish_event_async(self, event: EventEnvelope) -> str:
        return self.publish_event(event)


@pytest.fixture
def fake_queue() -> FakeSqsClient:
    return FakeSqsClient()


@pytest.fixture
async def client(
    session_factory: async_sessionmaker[AsyncSession],
    fake_queue: FakeSqsClient,
) -> AsyncGenerator[AsyncClient, None]:
    async def _override_get_session() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as session:
            yield session

    def _override_password_reset_service(session: SessionDep) -> PasswordResetService:
        return PasswordResetService(session, queue=fake_queue)

    app.dependency_overrides[get_session] = _override_get_session
    app.dependency_overrides[get_password_reset_service] = _override_password_reset_service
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


@pytest.fixture(autouse=True)
def clean_rate_limiter() -> None:
    """O limitador vive no processo: sem isso um teste contaminaria o proximo."""
    password_reset_rate_limiter.reset()
    yield
    password_reset_rate_limiter.reset()
