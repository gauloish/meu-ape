"""Aplicação principal FastAPI para o serviço de backend e inferência de Machine Learning."""

import importlib.metadata
import tomllib
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, cast

import joblib
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from huggingface_hub import hf_hub_download
from logging_config import config_logger
from loguru import logger
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from src.config import settings
from src.rate_limiter import limiter
from src.routers import health_router, prediction_router

config_logger(level=settings.log_level)


def load_model_from_hub() -> object:
    """Baixa o modelo do Hugging Face Hub (com cache em disco) e carrega em memória.

    Returns:
        object: Pipeline desserializado pronto para inferência, ou ``None`` se ``REPO_ID``
            não estiver configurado.
    """
    if not settings.repo_id:
        logger.warning(
            "REPO_ID não foi configurado nas variáveis de ambiente. "
            "A API iniciará sem carregar o modelo de ML até que a variável seja definida."
        )
        return None

    logger.info(
        f"Iniciando verificação/download do modelo do Hugging Face Hub... "
        f"(Repo: '{settings.repo_id}', Arquivo: '{settings.model_filename}')"
    )

    token = settings.hf_token if settings.hf_token else None
    cache_dir = str(settings.hf_cache_dir) if settings.hf_cache_dir else None

    # hf_hub_download faz cache local automaticamente baseado na ETag/hash do commit
    model_path = hf_hub_download(
        repo_id=settings.repo_id,
        filename=settings.model_filename,
        token=token,
        cache_dir=cache_dir,
    )

    logger.info(
        f"Artefato do modelo localizado em: {model_path}. Carregando em memória..."
    )
    model = joblib.load(model_path)
    logger.info("Modelo de Machine Learning carregado na memória com sucesso!")
    return model


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Gerenciador de ciclo de vida da aplicação FastAPI.

    - No startup: baixa ou reutiliza em cache o modelo do Hugging Face e carrega em ``app.state.model``.
    - No shutdown: libera referências para a coleta de lixo.

    Args:
        app (FastAPI): Instância da aplicação FastAPI.

    Yields:
        None: Controle devolvido enquanto a aplicação atende requisições.
    """
    logger.info("Iniciando backend da API de Imóveis...")

    try:
        app.state.model = load_model_from_hub()
    except Exception as exc:  # noqa: BLE001
        logger.error(
            f"Erro ao carregar o modelo do Hugging Face Hub na inicialização: {exc}",
            exc_info=True,
        )
        app.state.model = None

    yield

    logger.info("Encerrando a API e desalocando modelo da memória...")
    app.state.model = None


def _resolve_app_version() -> str:
    """Resolve a versão da aplicação a partir dos metadados do pacote ou do ``pyproject.toml``.

    Returns:
        str: Versão SemVer ativa da aplicação ou ``"0.0.0-dev"`` como fallback seguro.
    """
    try:
        return importlib.metadata.version("backend")
    except importlib.metadata.PackageNotFoundError:
        pyproject_path = Path(__file__).resolve().parents[1] / "pyproject.toml"
        if pyproject_path.is_file():
            data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
            version = data.get("project", {}).get("version")
            if isinstance(version, str) and version:
                return version
        return "0.0.0-dev"


app = FastAPI(
    title="Meu Apê - API de Inferência",
    description="API FastAPI de alta performance para inferência de preços de imóveis com modelo treinado XGBoost.",
    version=_resolve_app_version(),
    lifespan=lifespan,
)

# Rate Limiting global via SlowAPI
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, cast(Any, _rate_limit_exceeded_handler))

# Configuração de CORS segura (allow_credentials nunca ativo com wildcard '*')
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=settings.effective_cors_allow_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Registro de Roteadores
app.include_router(health_router)
app.include_router(prediction_router)
