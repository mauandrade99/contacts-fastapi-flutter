"""Schemas genericos de resposta."""

from __future__ import annotations

from math import ceil
from typing import Generic, Sequence, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    """Envelope padrao de paginacao."""

    items: list[T] = Field(description="Registros da pagina atual")
    total: int = Field(description="Total de registros encontrados", examples=[42])
    page: int = Field(description="Pagina atual (1-based)", examples=[1])
    page_size: int = Field(description="Tamanho da pagina", examples=[20])
    pages: int = Field(description="Quantidade total de paginas", examples=[3])

    @classmethod
    def create(cls, items: Sequence[T], total: int, page: int, page_size: int) -> "Page[T]":
        return cls(
            items=list(items),
            total=total,
            page=page,
            page_size=page_size,
            pages=ceil(total / page_size) if page_size else 0,
        )


class MessageResponse(BaseModel):
    detail: str = Field(examples=["Operacao realizada com sucesso."])


class ErrorResponse(BaseModel):
    """Formato unico de erro devolvido pela API."""

    detail: str = Field(examples=["Recurso nao encontrado."])
    code: str = Field(examples=["not_found"])


class HealthResponse(BaseModel):
    status: str = Field(examples=["ok"])
    database: str = Field(examples=["ok"])
    version: str = Field(examples=["1.0.0"])
    environment: str = Field(examples=["development"])
