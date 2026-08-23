"""Agregador das rotas da versao v1.

A API Key e exigida no nivel do router: qualquer endpoint novo em /api/v1 ja
nasce protegido, sem depender de o desenvolvedor lembrar da dependency.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api import auth, contacts
from app.core.dependencies import ApiKeyDep

api_router = APIRouter(dependencies=[ApiKeyDep])
api_router.include_router(auth.router)
api_router.include_router(contacts.router)
