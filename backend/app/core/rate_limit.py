"""Rate limiting em memoria (janela deslizante).

Escolha consciente para o MVP: o estado vive no processo da task. Com
`desired-count=1` no ECS isso equivale a um limite global; com N tasks cada uma
aplica o proprio contador, entao o limite efetivo passa a ser N x limite.

A alternativa correta para producao seria um contador compartilhado
(ElastiCache/Redis ou DynamoDB) ou uma regra rate-based no AWS WAF na frente do
ALB. Nenhum dos dois foi criado aqui: ambos adicionam servico e custo, e o item
14 do handoff pede autorizacao antes disso. A limitacao esta documentada em
docs/aws-async-password-recovery.md.

Nao ha camada duravel *unica*: o servico de recuperacao complementa este
limitador com uma checagem no proprio PostgreSQL (quantos tokens ja foram
emitidos para aquele usuario na janela), que sobrevive a restart e vale para
todas as tasks.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class SlidingWindowRateLimiter:
    """Permite no maximo `limit` eventos por chave dentro de `window_seconds`."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        # A app e async, mas o uvicorn pode rodar com varios workers/threads.
        self._lock = threading.Lock()

    def hit(self, key: str, *, limit: int, window_seconds: int) -> bool:
        """Registra uma tentativa. Devolve False quando o limite foi estourado.

        Quando o limite ja foi atingido a tentativa NAO e registrada: assim uma
        rajada continua nao empurra a janela para frente indefinidamente.
        """
        if limit <= 0:
            return False

        now = time.monotonic()
        cutoff = now - window_seconds

        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= limit:
                return False

            bucket.append(now)
            self._prune(cutoff)
            return True

    def _prune(self, cutoff: float) -> None:
        """Remove chaves ociosas para o dicionario nao crescer sem limite."""
        if len(self._hits) < 1024:
            return
        empty = [key for key, bucket in self._hits.items() if not bucket or bucket[-1] <= cutoff]
        for key in empty:
            self._hits.pop(key, None)

    def reset(self) -> None:
        """Limpa todo o estado (usado pelos testes)."""
        with self._lock:
            self._hits.clear()


# Instancia unica compartilhada pelo processo da API.
password_reset_rate_limiter = SlidingWindowRateLimiter()
