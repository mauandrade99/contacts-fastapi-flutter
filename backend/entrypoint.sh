#!/bin/sh
# ---------------------------------------------------------------------------
# Aguarda o banco, aplica as migrations e sobe a aplicacao.
# O mesmo entrypoint serve para o Docker local e, depois, para o ECS com RDS.
# ---------------------------------------------------------------------------
set -e

# O worker de e-mail nao fala com o PostgreSQL: ele consome SQS e envia SES.
# WAIT_FOR_DATABASE=false pula a espera e as migrations, e o mesmo entrypoint
# (e a mesma imagem) serve os dois processos.
if [ "${WAIT_FOR_DATABASE:-true}" = "true" ]; then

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

# RUN_MIGRATIONS=false permite subir a aplicacao sem aplicar migrations.
# Local e no laboratorio ECS (1 task) o default "true" e conveniente. Com
# varias tasks, defina false no Service e rode as migrations em uma task
# unica e controlada (ver docs/aws-deployment.md).
if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
    echo "[entrypoint] aplicando migrations..."
    alembic upgrade head
else
    echo "[entrypoint] RUN_MIGRATIONS=false - migrations ignoradas."
fi

else
    echo "[entrypoint] WAIT_FOR_DATABASE=false - banco e migrations ignorados."
fi

# Cria o usuario inicial quando ADMIN_* estao definidos (somente desenvolvimento).
if [ "${WAIT_FOR_DATABASE:-true}" = "true" ] && [ -n "${ADMIN_EMAIL:-}" ] && [ -n "${ADMIN_PASSWORD:-}" ]; then
    echo "[entrypoint] garantindo o usuario administrativo inicial..."
    python -m app.scripts.create_admin --non-interactive || true
fi

echo "[entrypoint] iniciando aplicacao..."
exec "$@"
