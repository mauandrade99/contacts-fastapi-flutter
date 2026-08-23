"""Health check."""

from __future__ import annotations

from httpx import AsyncClient


async def test_health_returns_ok_and_checks_database(client: AsyncClient) -> None:
    response = await client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"


async def test_health_does_not_require_api_key(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
