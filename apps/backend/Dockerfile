FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/repo/.venv/bin:$PATH"

# Dependência nativa OpenMP requerida por XGBoost/scikit-learn em imagens slim
RUN apt-get update && \
    apt-get install -y --no-install-recommends libgomp1 && \
    rm -rf /var/lib/apt/lists/*

# Instala o uv a partir da imagem oficial
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Cria um usuário não-root por segurança
RUN groupadd -g 1000 appgroup && \
    useradd -u 1000 -g appgroup -s /bin/bash -m appuser

WORKDIR /repo

# Copia metadados do workspace uv para resolução determinística com uv.lock
COPY pyproject.toml uv.lock ./
COPY apps/backend/pyproject.toml ./apps/backend/
COPY apps/geocoding-api/pyproject.toml ./apps/geocoding-api/
COPY apps/ingestion/pyproject.toml ./apps/ingestion/
COPY apps/ml-worker/pyproject.toml ./apps/ml-worker/
COPY notebooks/pyproject.toml ./notebooks/

# Copia pacotes locais do workspace consumidos pelo backend
COPY packages/logging-config/ ./packages/logging-config/
COPY packages/geocoding-client/ ./packages/geocoding-client/
COPY packages/ml-core/ ./packages/ml-core/

# Instala exclusivamente o pacote backend e suas dependências de produção no .venv
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package backend

# Copia o código-fonte do backend
COPY apps/backend/ ./apps/backend/

RUN chown -R appuser:appgroup /repo

WORKDIR /repo/apps/backend
USER appuser

ENV HOST=0.0.0.0 \
    PORT=8000

EXPOSE ${PORT}

CMD ["sh", "-c", "exec uvicorn src.main:app --host ${HOST:-0.0.0.0} --port ${PORT:-8000}"]
