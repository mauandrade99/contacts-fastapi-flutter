"""Integracoes com a AWS via boto3.

Todo acesso a servico AWS passa por este pacote - nenhuma chamada boto3 vive
em endpoint, service de dominio ou worker. Isso mantem um unico lugar para
configurar retry, timeout e regiao, e um unico ponto para mockar nos testes.
"""

from app.integrations.aws.client import get_ses_client, get_sqs_client
from app.integrations.aws.ses import SesMailer, get_mailer
from app.integrations.aws.sqs import SqsClient, SqsMessage, get_email_queue_client

__all__ = [
    "SesMailer",
    "SqsClient",
    "SqsMessage",
    "get_email_queue_client",
    "get_mailer",
    "get_ses_client",
    "get_sqs_client",
]
