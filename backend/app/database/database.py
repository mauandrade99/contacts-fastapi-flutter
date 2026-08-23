"""Engine e sessao assincrona do SQLAlchemy 2.

A URL vem inteiramente de `DATABASE_URL`, portanto trocar o Postgres local do
Docker por um Amazon RDS na proxima fase e apenas uma mudanca de variavel de
ambiente - nenhum codigo precisa ser alterado.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings


def _engine_kwargs() -> dict:
    kwargs: dict = {"echo": settings.db_echo, "pool_pre_ping": True, "future": True}
    # SQLite (usado nos testes) nao aceita parametros de pool do QueuePool.
    if not settings.database_url.startswith("sqlite"):
        kwargs["pool_size"] = settings.db_pool_size
        kwargs["max_overflow"] = settings.db_max_overflow
    return kwargs


engine: AsyncEngine = create_async_engine(settings.database_url, **_engine_kwargs())

AsyncSessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """Dependency do FastAPI que fornece uma sessao por requisicao."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def dispose_engine() -> None:
    """Fecha o pool de conexoes (chamado no shutdown da aplicacao)."""
    await engine.dispose()
