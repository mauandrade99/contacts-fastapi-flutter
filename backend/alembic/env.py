"""Ambiente do Alembic (engine assincrona do SQLAlchemy 2)."""

from __future__ import annotations

import asyncio
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import settings
from app.database.base import Base
from app.models import Contact, PasswordResetToken, User  # noqa: F401  (popula Base.metadata)

# No Windows o event loop padrao (Proactor) nao e compativel com o psycopg
# async. Sem isso, `alembic upgrade head` so funcionaria dentro do container.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# A URL sempre vem da variavel de ambiente DATABASE_URL.
#
# NAO usar config.set_main_option() aqui: o alembic.ini e lido por ConfigParser,
# que interpreta "%" como sintaxe de interpolacao. Uma senha percent-encoded
# (ex.: "%3D") quebraria a configuracao. Injetamos a URL direto no dicionario
# da secao, contornando o ConfigParser.

target_metadata = Base.metadata


def _configuration_with_url() -> dict:
    configuration = dict(config.get_section(config.config_ini_section, {}) or {})
    configuration["sqlalchemy.url"] = settings.database_url
    return configuration


def run_migrations_offline() -> None:
    context.configure(
        url=settings.sync_database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def _do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    connectable = async_engine_from_config(
        _configuration_with_url(),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(_do_run_migrations)

    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
