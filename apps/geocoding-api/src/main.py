"""Aplicação principal FastAPI da API de Geocodificação em Cache."""

import importlib.metadata
import tomllib
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, cast

import httpx
from fastapi import FastAPI
from logging_config import config_logger
from loguru import logger
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from src.config import settings
from src.database.base import Base
from src.database.engine import engine
from src.rate_limiter import limiter
from src.routers import geocoding_router, health_router

config_logger(level=settings.log_level)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Gerencia o ciclo de vida do cliente HTTPX e do pool do PostgreSQL.

    Args:
        app (FastAPI): Instância da aplicação FastAPI.

    Yields:
        None: Controle devolvido durante a execução ativa da aplicação.
    """
    logger.info("Iniciando a API de Geocodificação...")

    # Configure persistent global HTTP client
    limits = httpx.Limits(
        max_keepalive_connections=20, max_connections=100, keepalive_expiry=30.0
    )
    timeout = httpx.Timeout(15.0, connect=5.0)
    client = httpx.AsyncClient(
        limits=limits,
        timeout=timeout,
        headers={"User-Agent": settings.user_agent},
    )
    app.state.http_client = client

    # Verify/create DB tables (trata indisponibilidade graciosa durante boot em ambiente local/testes)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            logger.info("Tabelas do banco de dados verificadas/criadas com sucesso.")
    except Exception as e:  # noqa: BLE001
        logger.warning(
            f"Não foi possível conectar ao banco de dados na inicialização: {e}"
        )

    yield

    logger.info("Encerrando a API de Geocodificação e liberando recursos...")
    await client.aclose()
    await engine.dispose()


def _resolve_app_version() -> str:
    """Resolve a versão da aplicação a partir dos metadados do pacote ou do ``pyproject.toml``.

    Returns:
        str: Versão SemVer ativa da aplicação ou ``"0.0.0-dev"`` como fallback seguro.
    """
    try:
        return importlib.metadata.version("geocoding-api")
    except importlib.metadata.PackageNotFoundError:
        pyproject_path = Path(__file__).resolve().parents[1] / "pyproject.toml"
        if pyproject_path.is_file():
            data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
            version = data.get("project", {}).get("version")
            if isinstance(version, str) and version:
                return version
        return "0.0.0-dev"


app = FastAPI(
    title="API de Geocodificação em Cache",
    description="API FastAPI com cache PostgreSQL, servidor Nominatim, autenticação M2M via API Key e Rate Limiting.",
    version=_resolve_app_version(),
    lifespan=lifespan,
)

# Configura o SlowAPI Limiter globalmente
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, cast(Any, _rate_limit_exceeded_handler))

app.include_router(health_router)
app.include_router(geocoding_router)
