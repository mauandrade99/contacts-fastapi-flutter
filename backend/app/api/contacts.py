"""CRUD de contatos. Todos os endpoints exigem API Key + JWT."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query, Response, status

from app.core.dependencies import ContactServiceDep, CurrentUser
from app.schemas.common import ErrorResponse, Page
from app.schemas.contact import ContactCreate, ContactRead, ContactUpdate

router = APIRouter(prefix="/contacts", tags=["Contatos"])

ContactId = Annotated[int, Path(ge=1, description="Identificador do contato", examples=[1])]

_PROTECTED_RESPONSES: dict[int | str, dict] = {
    401: {"model": ErrorResponse, "description": "API Key ou JWT invalido"},
}
_NOT_FOUND: dict[int | str, dict] = {
    404: {"model": ErrorResponse, "description": "Contato nao encontrado"},
}


@router.get(
    "",
    response_model=Page[ContactRead],
    summary="Lista contatos com paginacao e busca",
    responses=_PROTECTED_RESPONSES,
)
async def list_contacts(
    service: ContactServiceDep,
    current_user: CurrentUser,
    page: Annotated[int, Query(ge=1, description="Pagina (1-based)")] = 1,
    page_size: Annotated[int, Query(ge=1, le=100, description="Registros por pagina")] = 20,
    search: Annotated[
        str | None,
        Query(max_length=150, description="Busca em name, email, company e phone"),
    ] = None,
) -> Page[ContactRead]:
    return await service.list_contacts(page=page, page_size=page_size, search=search)


@router.get(
    "/{contact_id}",
    response_model=ContactRead,
    summary="Consulta um contato",
    responses={**_PROTECTED_RESPONSES, **_NOT_FOUND},
)
async def get_contact(
    contact_id: ContactId,
    service: ContactServiceDep,
    current_user: CurrentUser,
) -> ContactRead:
    return await service.get_contact(contact_id)


@router.post(
    "",
    response_model=ContactRead,
    status_code=status.HTTP_201_CREATED,
    summary="Cria um contato",
    responses={
        **_PROTECTED_RESPONSES,
        422: {"model": ErrorResponse, "description": "Payload invalido"},
    },
)
async def create_contact(
    payload: ContactCreate,
    service: ContactServiceDep,
    current_user: CurrentUser,
) -> ContactRead:
    return await service.create_contact(payload, current_user)


@router.put(
    "/{contact_id}",
    response_model=ContactRead,
    summary="Atualiza um contato",
    responses={**_PROTECTED_RESPONSES, **_NOT_FOUND},
)
async def update_contact(
    contact_id: ContactId,
    payload: ContactUpdate,
    service: ContactServiceDep,
    current_user: CurrentUser,
) -> ContactRead:
    return await service.update_contact(contact_id, payload, current_user)


@router.delete(
    "/{contact_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Exclui um contato",
    responses={**_PROTECTED_RESPONSES, **_NOT_FOUND},
)
async def delete_contact(
    contact_id: ContactId,
    service: ContactServiceDep,
    current_user: CurrentUser,
) -> Response:
    await service.delete_contact(contact_id, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
