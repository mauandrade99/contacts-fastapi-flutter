"""Consumer da fila `contacts-email-queue`.

    poll SQS -> valida payload -> identifica event_type -> envia pelo SES
             -> confirma sucesso -> remove a mensagem da fila

Se qualquer etapa falhar a mensagem NAO e removida: ela volta a ficar visivel e
o SQS a reentrega. Depois de `maxReceiveCount` entregas sem sucesso, a politica
de redrive a move para `contacts-email-dlq`, onde ela pode ser inspecionada sem
travar o resto da fila.

Executar:

    python -m worker.email_worker
"""

from __future__ import annotations

import json
import signal
import sys
import time
from types import FrameType
from typing import Any

from pydantic import ValidationError

from app.core.config import settings
from app.core.logging import configure_logging, get_logger, set_correlation_id
from app.events.schemas import (
    EVENT_PASSWORD_RESET_REQUESTED,
    EventEnvelope,
    PasswordResetRequestedEvent,
    UnknownEventTypeError,
    parse_event,
)
from app.integrations.aws.ses import SesMailer
from app.integrations.aws.sqs import SqsClient, SqsMessage
from worker.idempotency import ProcessedEventCache

logger = get_logger("worker.email")

# Ao falhar, devolvemos a mensagem a fila com um atraso curto em vez de esperar
# o visibility timeout inteiro: acelera o retry sem transformar em busy loop.
RETRY_VISIBILITY_SECONDS = 10


class MessageProcessingError(RuntimeError):
    """Falha recuperavel: a mensagem deve voltar para a fila e ser retentada."""


class PermanentMessageError(RuntimeError):
    """Falha nao recuperavel: retentar nao vai ajudar (payload invalido).

    A mensagem tambem nao e removida - deixamos o SQS esgotar as tentativas e
    envia-la para a DLQ. Apagar aqui esconderia o problema; a DLQ o preserva
    para inspecao.
    """


class EmailWorker:
    def __init__(
        self,
        *,
        queue: SqsClient,
        mailer: SesMailer,
        processed: ProcessedEventCache | None = None,
    ) -> None:
        self._queue = queue
        self._mailer = mailer
        self._processed = processed or ProcessedEventCache()
        self._running = False

    # --- Ciclo de vida -----------------------------------------------------

    def request_stop(self) -> None:
        """Encerra apos terminar o lote atual (chamado pelo SIGTERM do ECS)."""
        if self._running:
            logger.info("worker_stop_requested")
        self._running = False

    def run_forever(self) -> None:
        self._running = True
        logger.info(
            "worker_started",
            extra={
                "queue_url": self._queue.queue_url,
                "wait_time_seconds": settings.sqs_wait_time_seconds,
                "visibility_timeout": settings.sqs_visibility_timeout_seconds,
                "max_messages_per_poll": settings.sqs_max_messages_per_poll,
            },
        )

        while self._running:
            try:
                processed = self.run_once()
            except Exception:  # noqa: BLE001 - o loop nao pode morrer
                # Falha no proprio ReceiveMessage (rede, credencial, throttling).
                logger.exception("worker_poll_failed")
                time.sleep(5)
                continue

            # Com long polling ativo o receive ja bloqueia ate 20s, entao nao ha
            # busy loop quando a fila esta vazia - nenhum sleep e necessario.
            if processed:
                logger.debug("worker_batch_done", extra={"messages": processed})

        logger.info("worker_stopped")

    def run_once(self) -> int:
        """Processa um lote. Devolve quantas mensagens foram recebidas."""
        messages = self._queue.receive_messages()
        for message in messages:
            self._handle_message(message)
        return len(messages)

    # --- Processamento -----------------------------------------------------

    def _handle_message(self, message: SqsMessage) -> None:
        logger.info(
            "sqs_message_received",
            extra={
                "message_id": message.message_id,
                "receive_count": message.receive_count,
            },
        )

        try:
            event = self._parse(message)
        except PermanentMessageError as error:
            # Nao apagamos: deixamos o redrive levar para a DLQ.
            logger.error(
                "sqs_message_invalid",
                extra={
                    "message_id": message.message_id,
                    "receive_count": message.receive_count,
                    "reason": str(error),
                },
            )
            return

        # O correlation_id do evento passa a carimbar todos os logs deste
        # processamento, ligando o worker a requisicao HTTP que o originou.
        set_correlation_id(event.correlation_id)

        if self._processed.seen(event.event_id):
            # Entrega duplicada (at-least-once): ja enviamos este e-mail.
            logger.info(
                "event_skipped_duplicate",
                extra={"event_id": event.event_id, "event_type": event.event_type},
            )
            self._queue.delete_message(message)
            return

        try:
            self._dispatch(event)
        except Exception as error:  # noqa: BLE001 - qualquer falha vira retry
            logger.exception(
                "event_processing_failed",
                extra={
                    "event_id": event.event_id,
                    "event_type": event.event_type,
                    "message_id": message.message_id,
                    "receive_count": message.receive_count,
                    "error_type": type(error).__name__,
                },
            )
            self._return_to_queue(message)
            return

        self._processed.remember(event.event_id)
        # A remocao acontece SOMENTE depois do sucesso confirmado do envio.
        self._queue.delete_message(message)
        logger.info(
            "event_processed",
            extra={"event_id": event.event_id, "event_type": event.event_type},
        )

    def _parse(self, message: SqsMessage) -> EventEnvelope:
        try:
            payload = message.payload()
        except (json.JSONDecodeError, ValueError) as error:
            raise PermanentMessageError(f"corpo nao e JSON valido: {error}") from error

        try:
            return parse_event(payload)
        except UnknownEventTypeError as error:
            raise PermanentMessageError(str(error)) from error
        except ValidationError as error:
            # `error` pode conter o valor dos campos; logamos so a contagem.
            raise PermanentMessageError(
                f"payload nao valida contra o schema ({error.error_count()} erro(s))"
            ) from error

    def _dispatch(self, event: EventEnvelope) -> None:
        if event.event_type == EVENT_PASSWORD_RESET_REQUESTED:
            assert isinstance(event, PasswordResetRequestedEvent)
            self._send_password_reset(event)
            return
        # parse_event ja garante que so chegam tipos conhecidos; este ramo so
        # e alcancado se um schema for registrado sem handler correspondente.
        raise MessageProcessingError(f"sem handler para event_type={event.event_type!r}")

    def _send_password_reset(self, event: PasswordResetRequestedEvent) -> None:
        # Nem o codigo nem o corpo do e-mail aparecem em log - apenas o
        # destinatario, o usuario e os identificadores.
        message_id = self._mailer.send_password_reset(
            to=event.email,
            user_name=event.user_name,
            code=event.reset_code,
            expires_in_minutes=event.expires_in_minutes,
        )
        logger.info(
            "password_reset_email_sent",
            extra={
                "user_id": event.user_id,
                "event_id": event.event_id,
                "ses_message_id": message_id,
            },
        )

    def _return_to_queue(self, message: SqsMessage) -> None:
        """Antecipa a reentrega. Se falhar, o visibility timeout resolve sozinho."""
        try:
            self._queue.extend_visibility(message, RETRY_VISIBILITY_SECONDS)
            logger.info(
                "sqs_message_returned_for_retry",
                extra={
                    "message_id": message.message_id,
                    "visible_in_seconds": RETRY_VISIBILITY_SECONDS,
                    "receive_count": message.receive_count,
                },
            )
        except Exception:  # noqa: BLE001
            logger.warning(
                "sqs_change_visibility_failed", extra={"message_id": message.message_id}
            )


def build_worker() -> EmailWorker:
    from app.integrations.aws.ses import get_mailer
    from app.integrations.aws.sqs import get_email_queue_client

    return EmailWorker(queue=get_email_queue_client(), mailer=get_mailer())


def main(argv: list[str] | None = None) -> int:
    configure_logging(level=settings.log_level, json_output=settings.log_json)

    if settings.is_api:
        # Sem APP_ROLE=worker o `Settings` exigiria API_KEY e JWT_SECRET_KEY em
        # producao - segredos que este processo nunca usa.
        logger.warning("worker_app_role_not_set", extra={"app_role": settings.app_role})

    try:
        worker = build_worker()
    except RuntimeError as error:
        # Fila ou remetente nao configurados: falhar rapido e mais util do que
        # um worker vivo que nunca entrega nada.
        logger.error("worker_misconfigured", extra={"reason": str(error)})
        return 1

    def _handle_signal(signum: int, _frame: FrameType | None) -> None:
        logger.info("worker_signal_received", extra={"signal": signum})
        worker.request_stop()

    # O ECS envia SIGTERM e espera 30s antes do SIGKILL: tempo suficiente para
    # terminar o lote em andamento sem perder mensagem (as nao confirmadas
    # simplesmente voltam a ficar visiveis).
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    worker.run_forever()
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
