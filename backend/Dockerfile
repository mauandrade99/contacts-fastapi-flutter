# syntax=docker/dockerfile:1

# ---------------------------------------------------------------------------
# Imagem unica e enxuta, pronta para publicar no Amazon ECR na proxima fase.
# Toda a configuracao chega por variavel de ambiente - nada e assado na imagem.
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# curl e usado apenas pelo HEALTHCHECK do container.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
# A MESMA imagem serve a API e ao worker - o que muda e o CMD (ver
# docs/aws-async-password-recovery.md). Manter duas imagens quase identicas
# dobraria o build, o push e a superficie de patch sem nenhum ganho.
COPY worker ./worker
COPY entrypoint.sh ./entrypoint.sh
RUN chmod +x ./entrypoint.sh \
    && sed -i 's/\r$//' ./entrypoint.sh

# A aplicacao nao roda como root.
RUN useradd --create-home --uid 1000 appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://localhost:8000/health || exit 1

ENTRYPOINT ["./entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
