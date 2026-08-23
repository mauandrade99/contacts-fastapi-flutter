"""CRUD de contatos."""

from __future__ import annotations

from httpx import AsyncClient

from app.models.user import User
from tests.conftest import API_KEY

BASE = "/api/v1/contacts"

PAYLOAD = {
    "name": "Joao Silva",
    "email": "joao@email.com",
    "phone": "11999999999",
    "company": "Empresa XPTO",
    "notes": "Cliente de teste",
}


async def _create(client: AsyncClient, headers: dict[str, str], **overrides) -> dict:
    response = await client.post(BASE, headers=headers, json={**PAYLOAD, **overrides})
    assert response.status_code == 201, response.text
    return response.json()


async def test_create_contact_returns_201(
    client: AsyncClient, auth_headers: dict[str, str], user: User
) -> None:
    response = await client.post(BASE, headers=auth_headers, json=PAYLOAD)

    assert response.status_code == 201
    body = response.json()
    assert body["id"] > 0
    assert body["name"] == PAYLOAD["name"]
    assert body["email"] == PAYLOAD["email"]
    assert body["created_by"] == user.id
    assert body["created_at"] and body["updated_at"]


async def test_create_contact_requires_name(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    response = await client.post(BASE, headers=auth_headers, json={"name": "   "})

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


async def test_create_contact_accepts_only_name(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    response = await client.post(BASE, headers=auth_headers, json={"name": "Maria"})

    assert response.status_code == 201
    body = response.json()
    assert body["email"] is None
    assert body["phone"] is None


async def test_create_contact_rejects_invalid_email(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    response = await client.post(
        BASE, headers=auth_headers, json={"name": "Maria", "email": "invalido"}
    )

    assert response.status_code == 422


async def test_list_contacts_is_paginated(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    for index in range(5):
        await _create(client, auth_headers, name=f"Contato {index}", email=None)

    response = await client.get(f"{BASE}?page=1&page_size=2", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 5
    assert body["page"] == 1
    assert body["page_size"] == 2
    assert body["pages"] == 3
    assert len(body["items"]) == 2

    page_two = await client.get(f"{BASE}?page=3&page_size=2", headers=auth_headers)
    assert len(page_two.json()["items"]) == 1


async def test_list_contacts_search_matches_all_expected_fields(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    await _create(client, auth_headers, name="Joao Silva", email="joao@email.com")
    await _create(
        client,
        auth_headers,
        name="Maria Souza",
        email="maria@outro.com",
        phone="21888887777",
        company="Acme Ltda",
    )

    async def search(term: str) -> list[dict]:
        response = await client.get(f"{BASE}?search={term}", headers=auth_headers)
        assert response.status_code == 200
        return response.json()["items"]

    assert [item["name"] for item in await search("joao")] == ["Joao Silva"]
    assert [item["name"] for item in await search("JOAO@EMAIL")] == ["Joao Silva"]
    assert [item["name"] for item in await search("acme")] == ["Maria Souza"]
    assert [item["name"] for item in await search("218888")] == ["Maria Souza"]
    assert await search("nao-existe-nada") == []


async def test_get_contact_returns_the_record(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    created = await _create(client, auth_headers)

    response = await client.get(f"{BASE}/{created['id']}", headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["id"] == created["id"]


async def test_get_unknown_contact_returns_404(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    response = await client.get(f"{BASE}/999999", headers=auth_headers)

    assert response.status_code == 404
    assert response.json()["code"] == "contact_not_found"


async def test_update_contact_changes_the_record(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    created = await _create(client, auth_headers)

    response = await client.put(
        f"{BASE}/{created['id']}",
        headers=auth_headers,
        json={
            "name": "Joao Silva Junior",
            "email": "joao.junior@email.com",
            "phone": "11911112222",
            "company": "Nova Empresa",
            "notes": None,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == created["id"]
    assert body["name"] == "Joao Silva Junior"
    assert body["company"] == "Nova Empresa"
    assert body["notes"] is None

    reread = await client.get(f"{BASE}/{created['id']}", headers=auth_headers)
    assert reread.json()["name"] == "Joao Silva Junior"


async def test_update_unknown_contact_returns_404(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    response = await client.put(f"{BASE}/999999", headers=auth_headers, json={"name": "X"})

    assert response.status_code == 404


async def test_delete_contact_returns_204_and_removes_it(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    created = await _create(client, auth_headers)

    response = await client.delete(f"{BASE}/{created['id']}", headers=auth_headers)

    assert response.status_code == 204
    assert response.content == b""

    reread = await client.get(f"{BASE}/{created['id']}", headers=auth_headers)
    assert reread.status_code == 404


async def test_delete_unknown_contact_returns_404(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    response = await client.delete(f"{BASE}/999999", headers=auth_headers)

    assert response.status_code == 404


async def test_crud_endpoints_require_authentication(client: AsyncClient) -> None:
    only_api_key = {"X-API-Key": API_KEY}

    assert (await client.get(BASE, headers=only_api_key)).status_code == 401
    assert (await client.post(BASE, headers=only_api_key, json=PAYLOAD)).status_code == 401
    assert (await client.put(f"{BASE}/1", headers=only_api_key, json=PAYLOAD)).status_code == 401
    assert (await client.delete(f"{BASE}/1", headers=only_api_key)).status_code == 401
