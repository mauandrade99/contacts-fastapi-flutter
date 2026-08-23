"""Ponto de entrada da aplicacao.

Responsavel apenas por montar a aplicacao (configuracao, logging, CORS,
handlers de excecao e routers). Nenhuma regra de negocio vive aqui.
"""

from __future__ import annotations

import asyncio
import sys
import time
import uuid
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.health import router as health_router
from app.api.router import api_router
from app.core.config import settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging, get_logger, set_correlation_id
from app.database.database import dispose_engine

# No Windows o event loop padrao (Proactor) nao e compativel com o psycopg
# async usado pelo SQLAlchemy. Necessario apenas para executar a aplicacao
# nativamente no Windows; dentro do container (Linux) nao tem efeito.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

configure_logging(level=settings.log_level, json_output=settings.log_json)
logger = get_logger("app")

DESCRIPTION = """
API de contatos.

### Autenticacao

Os endpoints protegidos exigem **as duas** credenciais ao mesmo tempo:

1. `X-API-Key: <API_KEY>` - identifica a aplicacao cliente;
2. `Authorization: Bearer <JWT>` - autentica o usuario.

`POST /api/v1/auth/login` exige apenas a API Key.

Para testar por aqui: clique em **Authorize**, informe a API Key em
`ApiKeyAuth`, faca o login e cole o `access_token` em `BearerAuth`.
"""


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    logger.info(
        "application_startup",
        extra={
            "app_name": settings.app_name,
            "version": settings.app_version,
            "environment": settings.app_env,
            # Nunca logamos a DATABASE_URL (contem credenciais).
            "database_driver": settings.database_url.split("://", 1)[0],
        },
    )
    yield
    await dispose_engine()
    logger.info("application_shutdown")


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=DESCRIPTION,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=False if "*" in settings.cors_origins_list else True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        """Correlaciona logs por requisicao e mede a duracao.

        O mesmo identificador vira `correlation_id` no ContextVar de logging e
        viaja no evento publicado no SQS, permitindo seguir a operacao ate o
        worker e o SES em uma unica busca no CloudWatch Logs Insights.
        """
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
        set_correlation_id(request_id)
        started = time.perf_counter()

        response = await call_next(request)

        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        response.headers["X-Request-ID"] = request_id
        logger.info(
            "request_handled",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": elapsed_ms,
            },
        )
        return response

    register_exception_handlers(app)

    app.include_router(health_router)
    app.include_router(api_router, prefix=settings.api_v1_prefix)

    return app


app = create_app()
