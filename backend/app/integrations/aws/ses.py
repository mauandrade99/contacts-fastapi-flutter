"""Envio de e-mail pelo Amazon SES (SDK boto3, nao SMTP).

Preferimos a API do SES ao SMTP tradicional: nao ha credencial SMTP para
guardar e rotacionar (a autenticacao e a propria IAM Task Role), o erro volta
tipado, e o `MessageId` devolvido permite correlacionar o envio no CloudWatch.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

PASSWORD_RESET_SUBJECT = "Recuperacao de senha"


class SenderNotConfiguredError(RuntimeError):
    """`SES_SENDER_EMAIL` ausente."""


@dataclass(frozen=True, slots=True)
class EmailContent:
    subject: str
    text_body: str
    html_body: str


def build_password_reset_email(
    *, user_name: str, code: str, expires_in_minutes: int
) -> EmailContent:
    """Monta o e-mail de recuperacao.

    Conteudo deliberadamente minimo: nome, codigo e prazo. Nada de dado
    pessoal extra, nada de link para o painel, nada que sirva para phishing
    caso a caixa de entrada seja comprometida.
    """
    greeting = f"Ola, {user_name.split()[0]}!" if user_name.strip() else "Ola!"

    text_body = (
        f"{greeting}\n\n"
        "Recebemos uma solicitacao para redefinir sua senha.\n\n"
        f"Seu codigo de recuperacao e:\n\n    {code}\n\n"
        f"Este codigo expira em {expires_in_minutes} minutos e so pode ser usado uma vez.\n\n"
        "Se voce nao solicitou a alteracao, ignore este e-mail - sua senha permanece a mesma.\n\n"
        "--\nContatos"
    )

    html_body = f"""<!doctype html>
<html lang="pt-BR">
  <body style="margin:0;padding:24px;background:#f4f5f7;font-family:Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:#1f2933;">
    <div style="max-width:480px;margin:0 auto;background:#ffffff;border-radius:12px;padding:32px;">
      <h1 style="margin:0 0 16px;font-size:20px;font-weight:600;">Recuperacao de senha</h1>
      <p style="margin:0 0 16px;font-size:15px;line-height:1.5;">{greeting}</p>
      <p style="margin:0 0 24px;font-size:15px;line-height:1.5;">
        Recebemos uma solicitacao para redefinir sua senha. Use o codigo abaixo no aplicativo:
      </p>
      <p style="margin:0 0 24px;text-align:center;">
        <span style="display:inline-block;padding:16px 28px;background:#eef2ff;border-radius:10px;
                     font-size:30px;letter-spacing:8px;font-weight:700;color:#3730a3;">{code}</span>
      </p>
      <p style="margin:0 0 16px;font-size:14px;line-height:1.5;color:#52606d;">
        O codigo expira em <strong>{expires_in_minutes} minutos</strong> e so pode ser usado uma vez.
      </p>
      <p style="margin:0;font-size:14px;line-height:1.5;color:#52606d;">
        Se voce nao solicitou a alteracao, ignore este e-mail - sua senha permanece a mesma.
      </p>
    </div>
  </body>
</html>"""

    return EmailContent(
        subject=PASSWORD_RESET_SUBJECT, text_body=text_body, html_body=html_body
    )


class SesMailer:
    def __init__(
        self,
        *,
        sender_email: str,
        sender_name: str = "",
        client: Any | None = None,
    ) -> None:
        if not sender_email:
            raise SenderNotConfiguredError(
                "SES_SENDER_EMAIL nao configurada - o worker nao consegue enviar e-mail."
            )
        self._sender_email = sender_email
        self._sender_name = sender_name
        self._client = client

    @property
    def client(self) -> Any:
        if self._client is None:
            from app.integrations.aws.client import get_ses_client

            self._client = get_ses_client()
        return self._client

    @property
    def source(self) -> str:
        """Remetente no formato `Nome <endereco>` quando ha nome configurado."""
        if self._sender_name:
            return f"{self._sender_name} <{self._sender_email}>"
        return self._sender_email

    def send(self, *, to: str, content: EmailContent) -> str:
        """Envia o e-mail e devolve o `MessageId` do SES."""
        response = self.client.send_email(
            FromEmailAddress=self.source,
            Destination={"ToAddresses": [to]},
            Content={
                "Simple": {
                    "Subject": {"Data": content.subject, "Charset": "UTF-8"},
                    "Body": {
                        "Text": {"Data": content.text_body, "Charset": "UTF-8"},
                        "Html": {"Data": content.html_body, "Charset": "UTF-8"},
                    },
                }
            },
        )
        message_id = response.get("MessageId", "")
        # O destinatario e logado; o codigo dentro do corpo, jamais.
        logger.info("ses_email_sent", extra={"to": to, "ses_message_id": message_id})
        return message_id

    def send_password_reset(
        self, *, to: str, user_name: str, code: str, expires_in_minutes: int
    ) -> str:
        content = build_password_reset_email(
            user_name=user_name, code=code, expires_in_minutes=expires_in_minutes
        )
        return self.send(to=to, content=content)


@lru_cache
def get_mailer() -> SesMailer:
    return SesMailer(
        sender_email=settings.ses_sender_email,
        sender_name=settings.ses_sender_name,
    )
