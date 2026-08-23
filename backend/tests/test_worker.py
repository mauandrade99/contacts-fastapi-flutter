"""Worker de e-mail: consumo do SQS, envio pelo SES, retry e idempotencia.

O SQS e o SES sao substituidos por dubles em memoria. Nenhum e-mail real e
enviado e nenhuma chamada sai para a AWS.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from app.core.config import settings
from app.events.schemas import PasswordResetRequestedEvent
from app.integrations.aws.client import _sqs_read_timeout
from app.integrations.aws.ses import SesMailer, build_password_reset_email
from app.integrations.aws.sqs import SqsMessage
from app.database.base import utcnow
from worker.email_worker import EmailWorker
from worker.idempotency import ProcessedEventCache

CODE = "483921"


class FakeQueue:
    """Fila em memoria com a mesma interface do `SqsClient` usada pelo worker."""

    queue_url = "https://sqs.test/contacts-email-queue"

    def __init__(self, messages: list[SqsMessage] | None = None) -> None:
        self.pending = list(messages or [])
        self.deleted: list[str] = []
        self.visibility_changes: list[tuple[str, int]] = []
        self.receive_error: Exception | None = None

    def receive_messages(self, **_: Any) -> list[SqsMessage]:
        if self.receive_error is not None:
            raise self.receive_error
        batch, self.pending = self.pending, []
        return batch

    def delete_message(self, message: SqsMessage) -> None:
        self.deleted.append(message.message_id)

    def extend_visibility(self, message: SqsMessage, seconds: int) -> None:
        self.visibility_changes.append((message.message_id, seconds))


class FakeSesClient:
    """Duble do cliente boto3 do SES v2."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail_times = 0

    def send_email(self, **kwargs: Any) -> dict[str, str]:
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("SES indisponivel")
        self.calls.append(kwargs)
        return {"MessageId": f"ses-{len(self.calls)}"}


def make_event(**overrides: Any) -> PasswordResetRequestedEvent:
    defaults: dict[str, Any] = {
        "correlation_id": "abc123",
        "user_id": 1,
        "email": "usuario@teste.com",
        "user_name": "Mauricio Andrade",
        "reset_code": CODE,
        "expires_at": utcnow(),
        "expires_in_minutes": 15,
    }
    defaults.update(overrides)
    return PasswordResetRequestedEvent(**defaults)


def make_message(body: str, *, message_id: str = "m1", receive_count: int = 1) -> SqsMessage:
    return SqsMessage(
        message_id=message_id,
        receipt_handle=f"receipt-{message_id}",
        body=body,
        receive_count=receive_count,
    )


@pytest.fixture
def ses_client() -> FakeSesClient:
    return FakeSesClient()


@pytest.fixture
def mailer(ses_client: FakeSesClient) -> SesMailer:
    return SesMailer(
        sender_email="no-reply@teste.local", sender_name="Contatos", client=ses_client
    )


def build_worker(queue: FakeQueue, mailer: SesMailer) -> EmailWorker:
    return EmailWorker(queue=queue, mailer=mailer, processed=ProcessedEventCache())


# ---------------------------------------------------------------------------
# Caminho feliz
# ---------------------------------------------------------------------------


def test_valid_message_sends_email_and_deletes_from_queue(
    mailer: SesMailer, ses_client: FakeSesClient
) -> None:
    event = make_event()
    queue = FakeQueue([make_message(event.model_dump_json())])

    build_worker(queue, mailer).run_once()

    assert len(ses_client.calls) == 1
    call = ses_client.calls[0]
    assert call["Destination"]["ToAddresses"] == ["usuario@teste.com"]
    assert call["Content"]["Simple"]["Subject"]["Data"] == "Recuperacao de senha"
    assert CODE in call["Content"]["Simple"]["Body"]["Text"]["Data"]
    # Removida da fila somente apos o sucesso confirmado.
    assert queue.deleted == ["m1"]


def test_sender_uses_configured_name(mailer: SesMailer, ses_client: FakeSesClient) -> None:
    queue = FakeQueue([make_message(make_event().model_dump_json())])

    build_worker(queue, mailer).run_once()

    assert ses_client.calls[0]["FromEmailAddress"] == "Contatos <no-reply@teste.local>"


def test_batch_processes_every_message(mailer: SesMailer, ses_client: FakeSesClient) -> None:
    messages = [
        make_message(make_event(user_id=index).model_dump_json(), message_id=f"m{index}")
        for index in range(1, 4)
    ]
    queue = FakeQueue(messages)

    received = build_worker(queue, mailer).run_once()

    assert received == 3
    assert len(ses_client.calls) == 3
    assert queue.deleted == ["m1", "m2", "m3"]


# ---------------------------------------------------------------------------
# Mensagens invalidas -> DLQ
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        "isto nao e json",
        json.dumps(["lista", "em", "vez", "de", "objeto"]),
        json.dumps({"event_type": "evento_desconhecido", "event_id": "x"}),
        json.dumps({"event_type": "password_reset_requested"}),  # campos faltando
        json.dumps({"sem_event_type": True}),
    ],
    ids=["json_invalido", "json_nao_objeto", "tipo_desconhecido", "campos_faltando", "sem_tipo"],
)
def test_invalid_message_is_not_deleted_so_it_reaches_the_dlq(
    mailer: SesMailer, ses_client: FakeSesClient, body: str
) -> None:
    queue = FakeQueue([make_message(body)])

    build_worker(queue, mailer).run_once()

    assert ses_client.calls == []
    # Sem delete: o SQS reentrega ate o maxReceiveCount e o redrive move para
    # a DLQ. Apagar aqui esconderia o payload defeituoso.
    assert queue.deleted == []


def test_unknown_extra_field_is_rejected(mailer: SesMailer, ses_client: FakeSesClient) -> None:
    """`extra="forbid"` evita que um produtor errado passe despercebido."""
    payload = json.loads(make_event().model_dump_json())
    payload["campo_novo_inesperado"] = "x"
    queue = FakeQueue([make_message(json.dumps(payload))])

    build_worker(queue, mailer).run_once()

    assert ses_client.calls == []
    assert queue.deleted == []


# ---------------------------------------------------------------------------
# Falha no SES -> retry
# ---------------------------------------------------------------------------


def test_ses_failure_keeps_message_in_queue_for_retry(
    mailer: SesMailer, ses_client: FakeSesClient
) -> None:
    ses_client.fail_times = 1
    queue = FakeQueue([make_message(make_event().model_dump_json())])

    build_worker(queue, mailer).run_once()

    assert queue.deleted == []
    # A visibilidade e encurtada para antecipar a reentrega.
    assert queue.visibility_changes == [("m1", 10)]


def test_message_succeeds_on_retry(mailer: SesMailer, ses_client: FakeSesClient) -> None:
    ses_client.fail_times = 1
    event = make_event()
    worker_queue = FakeQueue([make_message(event.model_dump_json())])
    worker = build_worker(worker_queue, mailer)

    worker.run_once()
    assert worker_queue.deleted == []

    # O SQS reentrega a mesma mensagem; desta vez o SES aceita.
    worker_queue.pending = [make_message(event.model_dump_json(), receive_count=2)]
    worker.run_once()

    assert len(ses_client.calls) == 1
    assert worker_queue.deleted == ["m1"]


def test_receive_failure_does_not_kill_the_loop(mailer: SesMailer) -> None:
    queue = FakeQueue()
    queue.receive_error = RuntimeError("rede indisponivel")
    worker = build_worker(queue, mailer)

    with pytest.raises(RuntimeError):
        worker.run_once()

    # `run_forever` captura essa excecao e continua; aqui garantimos que ela
    # sobe de `run_once` em vez de ser engolida silenciosamente.


# ---------------------------------------------------------------------------
# Idempotencia (at-least-once)
# ---------------------------------------------------------------------------


def test_duplicate_delivery_does_not_send_a_second_email(
    mailer: SesMailer, ses_client: FakeSesClient
) -> None:
    event = make_event()
    queue = FakeQueue([make_message(event.model_dump_json())])
    worker = build_worker(queue, mailer)

    worker.run_once()
    # Mesmo event_id chegando de novo: entrega duplicada do SQS Standard.
    queue.pending = [make_message(event.model_dump_json(), message_id="m2", receive_count=2)]
    worker.run_once()

    assert len(ses_client.calls) == 1
    # A duplicata e apagada: reprocessa-la nunca vai mudar nada.
    assert queue.deleted == ["m1", "m2"]


def test_distinct_events_are_both_processed(
    mailer: SesMailer, ses_client: FakeSesClient
) -> None:
    queue = FakeQueue(
        [
            make_message(make_event().model_dump_json(), message_id="m1"),
            make_message(make_event().model_dump_json(), message_id="m2"),
        ]
    )

    build_worker(queue, mailer).run_once()

    assert len(ses_client.calls) == 2


def test_failed_event_is_not_marked_as_processed(
    mailer: SesMailer, ses_client: FakeSesClient
) -> None:
    """A guarda de idempotencia so registra apos sucesso - senao perderiamos o e-mail."""
    ses_client.fail_times = 1
    event = make_event()
    queue = FakeQueue([make_message(event.model_dump_json())])
    worker = build_worker(queue, mailer)

    worker.run_once()
    queue.pending = [make_message(event.model_dump_json(), message_id="m2", receive_count=2)]
    worker.run_once()

    assert len(ses_client.calls) == 1
    assert queue.deleted == ["m2"]


def test_processed_cache_expires(monkeypatch: pytest.MonkeyPatch) -> None:
    cache = ProcessedEventCache(ttl_seconds=60)
    clock = {"now": 1_000.0}
    monkeypatch.setattr("worker.idempotency.time.monotonic", lambda: clock["now"])

    cache.remember("evento-1")
    assert cache.seen("evento-1")

    clock["now"] += 61
    assert not cache.seen("evento-1")


def test_processed_cache_respects_max_entries() -> None:
    cache = ProcessedEventCache(ttl_seconds=3600, max_entries=3)

    for index in range(5):
        cache.remember(f"evento-{index}")

    # Os mais antigos sao descartados primeiro (FIFO).
    assert not cache.seen("evento-0")
    assert cache.seen("evento-4")


# ---------------------------------------------------------------------------
# Conteudo do e-mail
# ---------------------------------------------------------------------------


def test_email_content_has_code_and_expiration() -> None:
    content = build_password_reset_email(
        user_name="Mauricio Andrade", code=CODE, expires_in_minutes=15
    )

    assert content.subject == "Recuperacao de senha"
    for body in (content.text_body, content.html_body):
        assert CODE in body
        assert "15" in body
        assert "Mauricio" in body


def test_email_content_handles_empty_name() -> None:
    content = build_password_reset_email(user_name="   ", code=CODE, expires_in_minutes=15)

    assert "Ola!" in content.text_body


def test_email_content_carries_no_extra_personal_data() -> None:
    content = build_password_reset_email(
        user_name="Mauricio Andrade", code=CODE, expires_in_minutes=15
    )

    for forbidden in ("password", "senha atual", "token", "JWT", "API"):
        assert forbidden not in content.text_body


# ---------------------------------------------------------------------------
# Configuracao do cliente boto3
# ---------------------------------------------------------------------------


def test_sqs_read_timeout_exceeds_long_polling_wait() -> None:
    """Regressao: read timeout menor que o long polling quebra o worker.

    Com `WaitTimeSeconds=20`, o SQS segura a conexao aberta ate 20 segundos
    esperando uma mensagem. Um read timeout de 15s fazia TODA chamada a uma
    fila vazia estourar - o worker registrava ReadTimeoutError a cada poll e
    nunca recebia nada. Só apareceu em producao porque, no teste local, a fila
    nunca estava vazia.
    """
    assert _sqs_read_timeout() > settings.sqs_wait_time_seconds


@pytest.mark.parametrize("wait_time", [0, 5, 20, 60])
def test_sqs_read_timeout_follows_the_configured_wait(
    monkeypatch: pytest.MonkeyPatch, wait_time: int
) -> None:
    monkeypatch.setattr(settings, "sqs_wait_time_seconds", wait_time)

    assert _sqs_read_timeout() > wait_time
