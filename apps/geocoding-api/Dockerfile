FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/monorepo/.venv/bin:$PATH"

# Instala o uv a partir da imagem oficial
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Cria usuário não-root por segurança
RUN groupadd -g 1000 appgroup && \
    useradd -u 1000 -g appgroup -s /bin/bash -m appuser

WORKDIR /monorepo

# Copia metadados do workspace uv para resolução determinística com uv.lock
COPY pyproject.toml uv.lock ./
COPY apps/backend/pyproject.toml ./apps/backend/
COPY apps/geocoding-api/pyproject.toml ./apps/geocoding-api/
COPY apps/ingestion/pyproject.toml ./apps/ingestion/
COPY apps/ml-worker/pyproject.toml ./apps/ml-worker/
COPY notebooks/pyproject.toml ./notebooks/

# Copia pacotes locais do workspace
COPY packages/logging-config/ ./packages/logging-config/
COPY packages/geocoding-client/ ./packages/geocoding-client/
COPY packages/ml-core/ ./packages/ml-core/

# Instala exclusivamente o pacote geocoding-api e suas dependências de produção
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package geocoding-api

# Copia o código-fonte da geocoding-api
COPY apps/geocoding-api/ ./apps/geocoding-api/

RUN chown -R appuser:appgroup /monorepo

WORKDIR /monorepo/apps/geocoding-api
USER appuser

ENV API_PORT=8002

EXPOSE ${API_PORT}

CMD ["sh", "-c", "exec uvicorn src.main:app --host 0.0.0.0 --port ${API_PORT:-8002}"]
