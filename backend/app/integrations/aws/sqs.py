"""Producer e consumer do Amazon SQS.

Um unico modulo cobre os dois lados porque o contrato e o mesmo: a API usa
`publish_event`, o worker usa `receive_events` / `delete_message` /
`extend_visibility`. As permissoes e que sao diferentes - cada Task Role
recebe so o que precisa (ver docs/aws-async-password-recovery.md).
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from app.core.config import settings
from app.core.logging import get_logger
from app.events.schemas import EventEnvelope

logger = get_logger(__name__)


class QueueNotConfiguredError(RuntimeError):
    """`SQS_EMAIL_QUEUE_URL` ausente."""


@dataclass(frozen=True, slots=True)
class SqsMessage:
    """Mensagem recebida da fila, ja separada do envelope do SQS."""

    message_id: str
    receipt_handle: str
    body: str
    # Quantas vezes esta mensagem ja foi entregue. Chegar perto do
    # maxReceiveCount significa que a proxima falha a manda para a DLQ.
    receive_count: int

    def payload(self) -> dict[str, Any]:
        """Corpo desserializado. Levanta `json.JSONDecodeError` se invalido."""
        data = json.loads(self.body)
        if not isinstance(data, dict):
            raise ValueError("corpo da mensagem nao e um objeto JSON")
        return data


class SqsClient:
    """Acesso a uma fila SQS especifica."""

    def __init__(self, queue_url: str, *, client: Any | None = None) -> None:
        if not queue_url:
            raise QueueNotConfiguredError(
                "SQS_EMAIL_QUEUE_URL nao configurada - a API nao consegue publicar eventos."
            )
        self._queue_url = queue_url
        self._client = client

    @property
    def queue_url(self) -> str:
        return self._queue_url

    @property
    def client(self) -> Any:
        if self._client is None:
            # Import tardio: mantem o boto3 fora do caminho de import da app
            # quando a fila nao e usada (testes, por exemplo).
            from app.integrations.aws.client import get_sqs_client

            self._client = get_sqs_client()
        return self._client

    # --- Producer ----------------------------------------------------------

    def publish_event(self, event: EventEnvelope) -> str:
        """Publica o evento e devolve o `MessageId` do SQS (chamada bloqueante)."""
        body = event.model_dump_json()
        attributes: dict[str, Any] = {
            # Atributos permitem filtrar/rotear sem abrir o corpo da mensagem.
            "event_type": {"DataType": "String", "StringValue": event.event_type},
            "event_version": {"DataType": "Number", "StringValue": str(event.event_version)},
        }
        if event.correlation_id:
            attributes["correlation_id"] = {
                "DataType": "String",
                "StringValue": event.correlation_id,
            }

        response = self.client.send_message(
            QueueUrl=self._queue_url,
            MessageBody=body,
            MessageAttributes=attributes,
        )
        message_id = response.get("MessageId", "")
        # Nunca logamos o corpo: ele contem o codigo de recuperacao.
        logger.info(
            "sqs_message_published",
            extra={
                "event_type": event.event_type,
                "event_id": event.event_id,
                "message_id": message_id,
            },
        )
        return message_id

    async def publish_event_async(self, event: EventEnvelope) -> str:
        """Versao nao bloqueante para uso dentro do FastAPI.

        O boto3 e sincrono; chamado direto na corrotina ele travaria o event
        loop durante o round-trip com o SQS.
        """
        return await asyncio.to_thread(self.publish_event, event)

    # --- Consumer ----------------------------------------------------------

    def receive_messages(
        self,
        *,
        max_messages: int | None = None,
        wait_time_seconds: int | None = None,
        visibility_timeout: int | None = None,
    ) -> list[SqsMessage]:
        """Long polling na fila. Devolve lista vazia quando nada chega."""
        response = self.client.receive_message(
            QueueUrl=self._queue_url,
            MaxNumberOfMessages=max_messages or settings.sqs_max_messages_per_poll,
            WaitTimeSeconds=(
                wait_time_seconds
                if wait_time_seconds is not None
                else settings.sqs_wait_time_seconds
            ),
            VisibilityTimeout=(
                visibility_timeout
                if visibility_timeout is not None
                else settings.sqs_visibility_timeout_seconds
            ),
            MessageAttributeNames=["All"],
            AttributeNames=["ApproximateReceiveCount"],
        )
        return [
            SqsMessage(
                message_id=raw.get("MessageId", ""),
                receipt_handle=raw["ReceiptHandle"],
                body=raw.get("Body", ""),
                receive_count=int(
                    raw.get("Attributes", {}).get("ApproximateReceiveCount", "1")
                ),
            )
            for raw in response.get("Messages", [])
        ]

    def delete_message(self, message: SqsMessage) -> None:
        """Remove a mensagem da fila. So deve ser chamado apos sucesso."""
        self.client.delete_message(
            QueueUrl=self._queue_url, ReceiptHandle=message.receipt_handle
        )

    def extend_visibility(self, message: SqsMessage, seconds: int) -> None:
        """Prolonga (ou encurta) o visibility timeout de uma mensagem.

        Usado para devolver a mensagem a fila imediatamente apos uma falha
        conhecida, em vez de esperar o timeout inteiro expirar.
        """
        self.client.change_message_visibility(
            QueueUrl=self._queue_url,
            ReceiptHandle=message.receipt_handle,
            VisibilityTimeout=seconds,
        )


@lru_cache
def get_email_queue_client() -> SqsClient:
    """Cliente da fila `contacts-email-queue`, resolvido de `SQS_EMAIL_QUEUE_URL`."""
    return SqsClient(settings.sqs_email_queue_url)
