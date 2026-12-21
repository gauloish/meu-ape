FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/monorepo/.venv/bin:$PATH"

# Dependência nativa OpenMP requerida por XGBoost/scikit-learn em imagens slim
RUN apt-get update && \
    apt-get install -y --no-install-recommends libgomp1 && \
    rm -rf /var/lib/apt/lists/*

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

# Copia pacotes locais do workspace consumidos pelo ml-worker
COPY packages/logging-config/ ./packages/logging-config/
COPY packages/geocoding-client/ ./packages/geocoding-client/
COPY packages/ml-core/ ./packages/ml-core/

# Instala exclusivamente o pacote ml-worker e suas dependências de produção
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package ml-worker

# Copia o código-fonte do ml-worker
COPY apps/ml-worker/ ./apps/ml-worker/

RUN chown -R appuser:appgroup /monorepo

WORKDIR /monorepo/apps/ml-worker
USER appuser

CMD ["sh", "-c", "exec python main.py --mode train --dataset-source \"${DATASET_SOURCE}\" --n-trials \"${N_TRIALS:-20}\" --k-folds \"${K_FOLDS:-5}\" --push-to-hub --repo-id \"${REPO_ID}\""]
