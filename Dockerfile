FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    RAG_ARTIFACTS_DIR=/app/artifacts/runtime \
    RAG_API_HOST=0.0.0.0 \
    RAG_API_PORT=8080

# Run as non-root user for container hardening
RUN groupadd --system app && useradd --system --gid app app

WORKDIR /app

COPY pyproject.toml ./
COPY configs ./configs
COPY evals ./evals
COPY src/callcenter_rag ./src/callcenter_rag
COPY data/index.json ./data/index.json

RUN mkdir -p /app/artifacts/runtime && chown -R app:app /app

USER app

# Build hybrid index at container build time (or mount persistent volume in prod)
RUN python -m callcenter_rag.cli ingest --source-mode index --input-index data/index.json

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz')" || exit 1

CMD ["python", "-m", "callcenter_rag.cli", "serve", "--host", "0.0.0.0", "--port", "8080"]
