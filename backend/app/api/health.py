"""Health check da aplicacao (usado pelo Docker e, futuramente, pelo ALB/ECS)."""

from __future__ import annotations

from fastapi import APIRouter, Response, status
from sqlalchemy import text

from app.core.config import settings
from app.core.dependencies import SessionDep
from app.core.logging import get_logger
from app.schemas.common import HealthResponse

router = APIRouter(tags=["Infraestrutura"])
logger = get_logger(__name__)


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Verifica a aplicacao e a conexao com o PostgreSQL",
)
async def health(session: SessionDep, response: Response) -> HealthResponse:
    """Nao exige API Key nem JWT: e consumido por orquestradores."""
    database_status = "ok"
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        logger.exception("health_check_database_failed")
        database_status = "unavailable"
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthResponse(
        status="ok" if database_status == "ok" else "degraded",
        database=database_status,
        version=settings.app_version,
        environment=settings.app_env,
    )
