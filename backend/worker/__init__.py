"""Worker de processamento assincrono.

Roda como processo separado da API (`python -m worker.email_worker`), mas
compartilha com ela os modulos de configuracao, logging, schemas de evento e
integracao AWS - nao ha duplicacao desses quatro.
"""
