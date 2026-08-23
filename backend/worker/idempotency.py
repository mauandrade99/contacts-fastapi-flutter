"""Guarda de idempotencia do consumer.

O SQS Standard entrega *at-least-once*: a mesma mensagem pode ser recebida mais
de uma vez, mesmo quando o processamento anterior deu certo (por exemplo, se o
`DeleteMessage` falhou depois de o SES aceitar o envio). "Uma mensagem = uma
execucao" nao vale, e o consumer precisa ser projetado assumindo isso.

Aqui a protecao e um cache TTL em memoria, indexado pelo `event_id` do
envelope. Escopo do que ele resolve e do que nao resolve:

  resolve ...... reentrega da mesma mensagem para a MESMA task dentro do TTL,
                 que e o caso dominante (visibility timeout expirado,
                 duplicacao interna do SQS, redeploy sem drenar a fila);
  nao resolve .. duas tasks do worker rodando em paralelo, ou reentrega depois
                 do TTL - cada processo tem o proprio cache.

Com `desired-count=1` (a configuracao deste laboratorio) as duas situacoes nao
ocorrem. Para escalar o worker horizontalmente, a evolucao natural e trocar
este cache por uma tabela de deduplicacao com TTL - DynamoDB com
`ConditionExpression: attribute_not_exists(event_id)` e o caminho mais direto,
e o PostgreSQL ja existente com um INSERT unico tambem serve.

O custo de uma falha aqui e conhecido e pequeno: o usuario recebe o mesmo
e-mail de recuperacao duas vezes, com o mesmo codigo. Nao ha efeito colateral
destrutivo - o envio de e-mail e naturalmente quase idempotente.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict


class ProcessedEventCache:
    """Cache de `event_id` ja processados, com TTL e tamanho maximo."""

    def __init__(self, *, ttl_seconds: int = 3600, max_entries: int = 10_000) -> None:
        self._ttl = ttl_seconds
        self._max_entries = max_entries
        self._entries: OrderedDict[str, float] = OrderedDict()
        self._lock = threading.Lock()

    def seen(self, event_id: str) -> bool:
        """True se o evento ja foi processado com sucesso e ainda esta no TTL."""
        now = time.monotonic()
        with self._lock:
            self._evict(now)
            expires_at = self._entries.get(event_id)
            return expires_at is not None and expires_at > now

    def remember(self, event_id: str) -> None:
        """Marca o evento como processado. Chamar SOMENTE apos sucesso."""
        now = time.monotonic()
        with self._lock:
            self._entries.pop(event_id, None)
            self._entries[event_id] = now + self._ttl
            self._evict(now)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def _evict(self, now: float) -> None:
        while self._entries:
            event_id, expires_at = next(iter(self._entries.items()))
            if expires_at > now:
                break
            self._entries.pop(event_id, None)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
