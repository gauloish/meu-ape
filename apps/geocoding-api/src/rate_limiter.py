"""Configuração de controle de taxa (Rate Limiting) por tier autenticado ou IP."""

import secrets

from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from src.config import settings


def get_remote_address_or_api_key(request: Request) -> str:
    """Retorna o identificador de bucket para o Rate Limiting.

    Apenas chaves válidas configuradas nos perfis ``ml`` ou ``app`` recebem
    buckets dedicados (``tier:ml`` / ``tier:app``). Chaves inválidas ou ausentes
    recaem sobre o endereço IP do cliente para evitar esgotamento de memória
    no storage em memória do SlowAPI e bypass de limite por rotação de chaves falsas.

    Args:
        request (Request): Requisição HTTP FastAPI.

    Returns:
        str: Identificador estável do bucket de rate limit.
    """
    api_key = request.headers.get("X-API-Key")

    if api_key:
        if secrets.compare_digest(api_key, settings.geo_api_key_ml):
            return "tier:ml"
        if secrets.compare_digest(api_key, settings.geo_api_key_app):
            return "tier:app"

    return f"ip:{get_remote_address(request)}"


limiter = Limiter(key_func=get_remote_address_or_api_key)


def get_rate_limit_default(key: str = "") -> str:
    """Retorna o limite de requisições unitárias conforme o identificador do cliente.

    Args:
        key (str, optional): Identificador retornado por ``get_remote_address_or_api_key``.
            Padrão é ``""``.

    Returns:
        str: Regra de limite de requisições no formato aceito pelo SlowAPI.
    """
    if key == "tier:ml":
        return settings.rate_limit_ml_default

    if key.startswith("key:"):
        api_key = key.split("key:", 1)[1]
        if secrets.compare_digest(api_key, settings.geo_api_key_ml):
            return settings.rate_limit_ml_default

    return settings.rate_limit_app_default


def get_rate_limit_batch(key: str = "") -> str:
    """Retorna o limite de requisições em lote conforme o identificador do cliente.

    Args:
        key (str, optional): Identificador retornado por ``get_remote_address_or_api_key``.
            Padrão é ``""``.

    Returns:
        str: Regra de limite de requisições em lote no formato aceito pelo SlowAPI.
    """
    if key == "tier:ml":
        return settings.rate_limit_ml_batch

    if key.startswith("key:"):
        api_key = key.split("key:", 1)[1]
        if secrets.compare_digest(api_key, settings.geo_api_key_ml):
            return settings.rate_limit_ml_batch

    return settings.rate_limit_app_batch
