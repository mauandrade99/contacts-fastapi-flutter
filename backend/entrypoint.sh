#!/bin/sh
# ---------------------------------------------------------------------------
# Aguarda o banco, aplica as migrations e sobe a aplicacao.
# O mesmo entrypoint serve para o Docker local e, depois, para o ECS com RDS.
# ---------------------------------------------------------------------------
set -e

echo "[entrypoint] aguardando o banco de dados..."
python - <<'PY'
import asyncio
import sys
import time

from sqlalchemy import text

from app.database.database import engine

TIMEOUT_SECONDS = 60


async def wait_for_database() -> None:
    deadline = time.monotonic() + TIMEOUT_SECONDS
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            async with engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
            await engine.dispose()
            print("[entrypoint] banco de dados disponivel.")
            return
        except Exception as exc:  # noqa: BLE001 - qualquer falha significa "ainda nao subiu"
            last_error = exc
            await asyncio.sleep(1)
    print(f"[entrypoint] banco indisponivel apos {TIMEOUT_SECONDS}s: {type(last_error).__name__}", file=sys.stderr)
    raise SystemExit(1)


asyncio.run(wait_for_database())
PY

echo "[entrypoint] aplicando migrations..."
alembic upgrade head

# Cria o usuario inicial quando ADMIN_* estao definidos (somente desenvolvimento).
if [ -n "${ADMIN_EMAIL:-}" ] && [ -n "${ADMIN_PASSWORD:-}" ]; then
    echo "[entrypoint] garantindo o usuario administrativo inicial..."
    python -m app.scripts.create_admin --non-interactive || true
fi

echo "[entrypoint] iniciando aplicacao..."
exec "$@"
