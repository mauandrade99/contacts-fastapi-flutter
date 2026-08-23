"""Recuperacao de senha: forgot-password e reset-password.

Nenhum teste fala com a AWS: a fila e substituida pelo `FakeSqsClient` da
conftest, entao o codigo exercitado vai da rota ate a borda do boto3.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import generate_reset_code, hash_reset_code
from app.database.base import as_utc, utcnow
from app.events.schemas import EVENT_PASSWORD_RESET_REQUESTED, PasswordResetRequestedEvent
from app.models.password_reset_token import PasswordResetToken
from app.models.user import User
from app.schemas.auth import FORGOT_PASSWORD_NEUTRAL_MESSAGE
from tests.conftest import API_KEY, USER_EMAIL, USER_PASSWORD, FakeSqsClient

FORGOT_URL = "/api/v1/auth/forgot-password"
RESET_URL = "/api/v1/auth/reset-password"
LOGIN_URL = "/api/v1/auth/login"
NEW_PASSWORD = "NovaSenhaSegura1"


async def _tokens_of(session: AsyncSession, user_id: int) -> list[PasswordResetToken]:
    result = await session.execute(
        select(PasswordResetToken)
        .where(PasswordResetToken.user_id == user_id)
        .order_by(PasswordResetToken.id)
    )
    return list(result.scalars())


async def _request_code(
    client: AsyncClient, fake_queue: FakeSqsClient, email: str = USER_EMAIL
) -> str:
    """Dispara o forgot-password e devolve o codigo que iria por e-mail."""
    response = await client.post(
        FORGOT_URL, headers={"X-API-Key": API_KEY}, json={"email": email}
    )
    assert response.status_code == 202, response.text
    event = fake_queue.published[-1]
    assert isinstance(event, PasswordResetRequestedEvent)
    return event.reset_code


# ---------------------------------------------------------------------------
# forgot-password
# ---------------------------------------------------------------------------


async def test_forgot_password_for_existing_email_publishes_event(
    client: AsyncClient, db_session: AsyncSession, user: User, fake_queue: FakeSqsClient
) -> None:
    response = await client.post(
        FORGOT_URL, headers={"X-API-Key": API_KEY}, json={"email": USER_EMAIL}
    )

    assert response.status_code == 202
    assert response.json() == {"message": FORGOT_PASSWORD_NEUTRAL_MESSAGE}

    assert len(fake_queue.published) == 1
    event = fake_queue.published[0]
    assert event.event_type == EVENT_PASSWORD_RESET_REQUESTED
    assert event.event_version == 1
    assert event.user_id == user.id
    assert event.email == USER_EMAIL
    assert event.expires_in_minutes == settings.password_reset_expire_minutes
    # O envelope precisa carregar os campos que permitem idempotencia e rastreio.
    assert event.event_id
    assert event.correlation_id

    tokens = await _tokens_of(db_session, user.id)
    assert len(tokens) == 1


async def test_forgot_password_for_unknown_email_returns_same_response(
    client: AsyncClient, user: User, fake_queue: FakeSqsClient
) -> None:
    existing = await client.post(
        FORGOT_URL, headers={"X-API-Key": API_KEY}, json={"email": USER_EMAIL}
    )
    unknown = await client.post(
        FORGOT_URL,
        headers={"X-API-Key": API_KEY},
        json={"email": "nao-existe@teste.com"},
    )

    # Mesmo status e mesmo corpo: nada distingue os dois casos (item 12).
    assert unknown.status_code == existing.status_code == 202
    assert unknown.json() == existing.json()
    # Mas nenhum evento e publicado para o e-mail desconhecido.
    assert len(fake_queue.published) == 1


async def test_forgot_password_for_inactive_user_does_not_publish(
    client: AsyncClient, db_session: AsyncSession, user: User, fake_queue: FakeSqsClient
) -> None:
    user.active = False
    db_session.add(user)
    await db_session.commit()

    response = await client.post(
        FORGOT_URL, headers={"X-API-Key": API_KEY}, json={"email": USER_EMAIL}
    )

    assert response.status_code == 202
    assert fake_queue.published == []


@pytest.mark.parametrize(
    "headers",
    [{}, {"X-API-Key": "chave-errada"}],
    ids=["api_key_ausente", "api_key_invalida"],
)
async def test_forgot_password_without_valid_api_key_returns_401(
    client: AsyncClient, headers: dict[str, str], fake_queue: FakeSqsClient
) -> None:
    response = await client.post(FORGOT_URL, headers=headers, json={"email": USER_EMAIL})

    assert response.status_code == 401
    assert response.json()["code"] == "invalid_api_key"
    assert fake_queue.published == []


async def test_forgot_password_does_not_require_jwt(
    client: AsyncClient, user: User, fake_queue: FakeSqsClient
) -> None:
    """O usuario perdeu o acesso: exigir JWT tornaria o fluxo inutil (item 29)."""
    response = await client.post(
        FORGOT_URL, headers={"X-API-Key": API_KEY}, json={"email": USER_EMAIL}
    )

    assert response.status_code == 202
    assert len(fake_queue.published) == 1


async def test_forgot_password_stores_only_the_hash(
    client: AsyncClient, db_session: AsyncSession, user: User, fake_queue: FakeSqsClient
) -> None:
    code = await _request_code(client, fake_queue)

    tokens = await _tokens_of(db_session, user.id)
    stored = tokens[-1]
    # O codigo em texto puro nao aparece em lugar nenhum da linha.
    assert code not in stored.token_hash
    assert stored.token_hash == hash_reset_code(code, user_id=user.id)
    assert len(stored.token_hash) == 64
    assert stored.used_at is None
    assert stored.attempt_count == 0


async def test_generated_code_has_expected_shape(
    client: AsyncClient, user: User, fake_queue: FakeSqsClient
) -> None:
    code = await _request_code(client, fake_queue)

    assert len(code) == settings.password_reset_code_length
    assert code.isdigit()


def test_generated_codes_are_not_repeated() -> None:
    """Sanidade do gerador: `secrets` nao produz a mesma saida repetidamente."""
    codes = {generate_reset_code() for _ in range(200)}

    assert len(codes) > 150
    assert all(len(code) == settings.password_reset_code_length for code in codes)
    assert all(code.isdigit() for code in codes)


async def test_token_expiration_follows_configuration(
    client: AsyncClient, db_session: AsyncSession, user: User, fake_queue: FakeSqsClient
) -> None:
    before = utcnow()
    await _request_code(client, fake_queue)

    stored = (await _tokens_of(db_session, user.id))[-1]
    expected = before + timedelta(minutes=settings.password_reset_expire_minutes)
    # Tolerancia de um minuto cobre a latencia entre a leitura e a gravacao.
    assert abs((as_utc(stored.expires_at) - expected).total_seconds()) < 60


async def test_new_request_invalidates_previous_token(
    client: AsyncClient, db_session: AsyncSession, user: User, fake_queue: FakeSqsClient
) -> None:
    first_code = await _request_code(client, fake_queue)
    await _request_code(client, fake_queue)

    tokens = await _tokens_of(db_session, user.id)
    assert len(tokens) == 2
    # Somente o mais recente continua ativo (item 11).
    assert tokens[0].used_at is not None
    assert tokens[1].used_at is None

    response = await client.post(
        RESET_URL,
        headers={"X-API-Key": API_KEY},
        json={"email": USER_EMAIL, "code": first_code, "new_password": NEW_PASSWORD},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_reset_code"


async def test_forgot_password_rate_limit_per_ip_returns_429(
    client: AsyncClient, user: User, fake_queue: FakeSqsClient
) -> None:
    limit = settings.password_reset_max_requests_per_ip
    last = None
    for index in range(limit + 1):
        last = await client.post(
            FORGOT_URL,
            headers={"X-API-Key": API_KEY},
            # E-mails diferentes: o que estoura aqui e o limite por IP.
            json={"email": f"usuario{index}@teste.com"},
        )

    assert last is not None
    assert last.status_code == 429
    assert last.json()["code"] == "rate_limited"


async def test_forgot_password_rate_limit_per_email_stays_neutral(
    client: AsyncClient, db_session: AsyncSession, user: User, fake_queue: FakeSqsClient
) -> None:
    """Estourar o limite por e-mail NAO pode devolver 429.

    Um 429 apenas para e-mails cadastrados seria o mesmo oraculo de enumeracao
    que a resposta neutra existe para evitar.
    """
    limit = settings.password_reset_max_requests_per_email
    for _ in range(limit + 2):
        response = await client.post(
            FORGOT_URL, headers={"X-API-Key": API_KEY}, json={"email": USER_EMAIL}
        )
        assert response.status_code == 202
        assert response.json() == {"message": FORGOT_PASSWORD_NEUTRAL_MESSAGE}

    # Publicacoes e tokens param no limite, mesmo com a resposta seguindo igual.
    assert len(fake_queue.published) == limit
    assert len(await _tokens_of(db_session, user.id)) == limit


async def test_forgot_password_with_malformed_email_returns_422(
    client: AsyncClient, fake_queue: FakeSqsClient
) -> None:
    response = await client.post(
        FORGOT_URL, headers={"X-API-Key": API_KEY}, json={"email": "nao-e-email"}
    )

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    assert fake_queue.published == []


async def test_event_payload_carries_no_secret(
    client: AsyncClient, user: User, fake_queue: FakeSqsClient
) -> None:
    await _request_code(client, fake_queue)
    payload = fake_queue.published[0].model_dump()

    assert set(payload) == {
        "event_type",
        "event_version",
        "event_id",
        "created_at",
        "correlation_id",
        "user_id",
        "email",
        "user_name",
        "reset_code",
        "expires_at",
        "expires_in_minutes",
    }
    serialized = fake_queue.published[0].model_dump_json()
    for forbidden in (user.password_hash, settings.api_key, settings.jwt_secret_key):
        assert forbidden not in serialized


# ---------------------------------------------------------------------------
# reset-password
# ---------------------------------------------------------------------------


async def test_reset_password_with_valid_code_changes_password(
    client: AsyncClient, db_session: AsyncSession, user: User, fake_queue: FakeSqsClient
) -> None:
    code = await _request_code(client, fake_queue)

    response = await client.post(
        RESET_URL,
        headers={"X-API-Key": API_KEY},
        json={"email": USER_EMAIL, "code": code, "new_password": NEW_PASSWORD},
    )

    assert response.status_code == 200
    assert response.json() == {"message": "Senha alterada com sucesso."}

    # A senha antiga deixa de valer e a nova funciona.
    old = await client.post(
        LOGIN_URL,
        headers={"X-API-Key": API_KEY},
        json={"email": USER_EMAIL, "password": USER_PASSWORD},
    )
    assert old.status_code == 401

    new = await client.post(
        LOGIN_URL,
        headers={"X-API-Key": API_KEY},
        json={"email": USER_EMAIL, "password": NEW_PASSWORD},
    )
    assert new.status_code == 200


async def test_reset_password_marks_token_as_used(
    client: AsyncClient, db_session: AsyncSession, user: User, fake_queue: FakeSqsClient
) -> None:
    code = await _request_code(client, fake_queue)

    await client.post(
        RESET_URL,
        headers={"X-API-Key": API_KEY},
        json={"email": USER_EMAIL, "code": code, "new_password": NEW_PASSWORD},
    )

    stored = (await _tokens_of(db_session, user.id))[-1]
    await db_session.refresh(stored)
    assert stored.used_at is not None


async def test_used_code_cannot_be_reused(
    client: AsyncClient, user: User, fake_queue: FakeSqsClient
) -> None:
    code = await _request_code(client, fake_queue)
    body = {"email": USER_EMAIL, "code": code, "new_password": NEW_PASSWORD}

    first = await client.post(RESET_URL, headers={"X-API-Key": API_KEY}, json=body)
    assert first.status_code == 200

    second = await client.post(
        RESET_URL,
        headers={"X-API-Key": API_KEY},
        json={"email": USER_EMAIL, "code": code, "new_password": "OutraSenha123"},
    )
    assert second.status_code == 400
    assert second.json()["code"] == "invalid_reset_code"


async def test_reset_password_with_wrong_code_returns_400(
    client: AsyncClient, user: User, fake_queue: FakeSqsClient
) -> None:
    code = await _request_code(client, fake_queue)
    wrong = "000000" if code != "000000" else "111111"

    response = await client.post(
        RESET_URL,
        headers={"X-API-Key": API_KEY},
        json={"email": USER_EMAIL, "code": wrong, "new_password": NEW_PASSWORD},
    )

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_reset_code"


async def test_reset_password_with_expired_code_returns_400(
    client: AsyncClient, db_session: AsyncSession, user: User, fake_queue: FakeSqsClient
) -> None:
    code = await _request_code(client, fake_queue)

    stored = (await _tokens_of(db_session, user.id))[-1]
    stored.expires_at = utcnow() - timedelta(seconds=1)
    db_session.add(stored)
    await db_session.commit()

    response = await client.post(
        RESET_URL,
        headers={"X-API-Key": API_KEY},
        json={"email": USER_EMAIL, "code": code, "new_password": NEW_PASSWORD},
    )

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_reset_code"


async def test_failed_attempts_are_counted(
    client: AsyncClient, db_session: AsyncSession, user: User, fake_queue: FakeSqsClient
) -> None:
    await _request_code(client, fake_queue)

    for _ in range(2):
        await client.post(
            RESET_URL,
            headers={"X-API-Key": API_KEY},
            json={"email": USER_EMAIL, "code": "999999", "new_password": NEW_PASSWORD},
        )

    stored = (await _tokens_of(db_session, user.id))[-1]
    await db_session.refresh(stored)
    assert stored.attempt_count == 2


async def test_code_stops_working_after_max_attempts(
    client: AsyncClient, user: User, fake_queue: FakeSqsClient
) -> None:
    code = await _request_code(client, fake_queue)
    wrong = "000000" if code != "000000" else "111111"

    for _ in range(settings.password_reset_max_attempts):
        failed = await client.post(
            RESET_URL,
            headers={"X-API-Key": API_KEY},
            json={"email": USER_EMAIL, "code": wrong, "new_password": NEW_PASSWORD},
        )
        assert failed.status_code == 400

    # O codigo CERTO tambem para de funcionar apos o limite (item 10).
    response = await client.post(
        RESET_URL,
        headers={"X-API-Key": API_KEY},
        json={"email": USER_EMAIL, "code": code, "new_password": NEW_PASSWORD},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_reset_code"

    still_old = await client.post(
        LOGIN_URL,
        headers={"X-API-Key": API_KEY},
        json={"email": USER_EMAIL, "password": USER_PASSWORD},
    )
    assert still_old.status_code == 200


async def test_reset_password_for_unknown_email_returns_same_error(
    client: AsyncClient, user: User, fake_queue: FakeSqsClient
) -> None:
    code = await _request_code(client, fake_queue)

    unknown = await client.post(
        RESET_URL,
        headers={"X-API-Key": API_KEY},
        json={
            "email": "nao-existe@teste.com",
            "code": code,
            "new_password": NEW_PASSWORD,
        },
    )
    wrong_code = await client.post(
        RESET_URL,
        headers={"X-API-Key": API_KEY},
        json={"email": USER_EMAIL, "code": "000000", "new_password": NEW_PASSWORD},
    )

    assert unknown.status_code == wrong_code.status_code == 400
    assert unknown.json() == wrong_code.json()


async def test_reset_password_without_pending_request_returns_400(
    client: AsyncClient, user: User
) -> None:
    response = await client.post(
        RESET_URL,
        headers={"X-API-Key": API_KEY},
        json={"email": USER_EMAIL, "code": "123456", "new_password": NEW_PASSWORD},
    )

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_reset_code"


@pytest.mark.parametrize(
    "new_password",
    ["curta", "", "x" * 73],
    ids=["menor_que_8", "vazia", "acima_de_72_bytes"],
)
async def test_reset_password_rejects_password_outside_policy(
    client: AsyncClient, user: User, fake_queue: FakeSqsClient, new_password: str
) -> None:
    code = await _request_code(client, fake_queue)

    response = await client.post(
        RESET_URL,
        headers={"X-API-Key": API_KEY},
        json={"email": USER_EMAIL, "code": code, "new_password": new_password},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


@pytest.mark.parametrize(
    "headers",
    [{}, {"X-API-Key": "chave-errada"}],
    ids=["api_key_ausente", "api_key_invalida"],
)
async def test_reset_password_without_valid_api_key_returns_401(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    response = await client.post(
        RESET_URL,
        headers=headers,
        json={"email": USER_EMAIL, "code": "123456", "new_password": NEW_PASSWORD},
    )

    assert response.status_code == 401
    assert response.json()["code"] == "invalid_api_key"


async def test_reset_password_does_not_require_jwt(
    client: AsyncClient, user: User, fake_queue: FakeSqsClient
) -> None:
    code = await _request_code(client, fake_queue)

    response = await client.post(
        RESET_URL,
        headers={"X-API-Key": API_KEY},
        json={"email": USER_EMAIL, "code": code, "new_password": NEW_PASSWORD},
    )

    assert response.status_code == 200


async def test_code_of_one_user_does_not_work_for_another(
    client: AsyncClient, db_session: AsyncSession, user: User, fake_queue: FakeSqsClient
) -> None:
    """O hash e vinculado ao `user_id`, entao um codigo nao vaza entre contas."""
    from app.core.security import hash_password

    other = User(
        name="Outro",
        email="outro@teste.com",
        password_hash=hash_password(USER_PASSWORD),
        active=True,
    )
    db_session.add(other)
    await db_session.commit()
    await db_session.refresh(other)

    code = await _request_code(client, fake_queue)
    # O outro usuario pede o proprio codigo, para ter um token ativo.
    await _request_code(client, fake_queue, email="outro@teste.com")

    response = await client.post(
        RESET_URL,
        headers={"X-API-Key": API_KEY},
        json={"email": "outro@teste.com", "code": code, "new_password": NEW_PASSWORD},
    )

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_reset_code"
