"""Cria o primeiro usuario administrativo.

Uso interativo (recomendado):

    python -m app.scripts.create_admin

Uso nao interativo (apenas para preparar o ambiente de desenvolvimento;
le ADMIN_NAME / ADMIN_EMAIL / ADMIN_PASSWORD do ambiente):

    python -m app.scripts.create_admin --non-interactive

Nenhuma senha padrao existe no codigo: se as variaveis nao estiverem
preenchidas, o script falha explicitamente.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys

from pydantic import ValidationError as PydanticValidationError

from app.core.config import settings
from app.core.exceptions import ConflictError
from app.database.database import AsyncSessionLocal, dispose_engine
from app.schemas.user import UserCreate
from app.services.auth_service import AuthService

MIN_PASSWORD_LENGTH = 8


def _prompt_credentials() -> tuple[str, str, str]:
    name = input("Nome: ").strip()
    email = input("E-mail: ").strip()
    password = getpass.getpass("Senha: ")
    confirmation = getpass.getpass("Confirme a senha: ")

    if password != confirmation:
        raise SystemExit("As senhas nao conferem.")
    return name, email, password


def _env_credentials() -> tuple[str, str, str]:
    if not (settings.admin_name and settings.admin_email and settings.admin_password):
        raise SystemExit(
            "Modo nao interativo exige ADMIN_NAME, ADMIN_EMAIL e ADMIN_PASSWORD no ambiente."
        )
    return settings.admin_name.strip(), settings.admin_email.strip(), settings.admin_password


async def _create(name: str, email: str, password: str) -> int:
    try:
        payload = UserCreate(name=name, email=email, password=password)
    except PydanticValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()
        )
        raise SystemExit(f"Dados invalidos -> {problems}") from None

    async with AsyncSessionLocal() as session:
        service = AuthService(session)
        try:
            user = await service.create_user(payload)
        except ConflictError as exc:
            raise SystemExit(str(exc.message)) from None
    return user.id


async def _main_async(non_interactive: bool) -> None:
    name, email, password = _env_credentials() if non_interactive else _prompt_credentials()

    if len(password) < MIN_PASSWORD_LENGTH:
        raise SystemExit(f"A senha deve ter ao menos {MIN_PASSWORD_LENGTH} caracteres.")

    try:
        user_id = await _create(name, email, password)
    finally:
        await dispose_engine()

    print(f"Usuario criado com sucesso (id={user_id}, email={email.strip().lower()}).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Cria o primeiro usuario administrativo.")
    parser.add_argument(
        "--non-interactive",
        action="store_true",
        help="Le ADMIN_NAME/ADMIN_EMAIL/ADMIN_PASSWORD do ambiente em vez de perguntar.",
    )
    args = parser.parse_args()

    try:
        asyncio.run(_main_async(args.non_interactive))
    except KeyboardInterrupt:  # pragma: no cover
        print("\nCancelado.", file=sys.stderr)
        raise SystemExit(130) from None


if __name__ == "__main__":
    main()
