"""Configuração do limitador de taxa (Rate Limiting) do backend via SlowAPI."""

from slowapi import Limiter
from slowapi.util import get_remote_address

from src.config import settings

limiter = Limiter(key_func=get_remote_address)


def get_predict_rate_limit() -> str:
    """Retorna a regra de rate limiting ativa para o endpoint ``POST /predict``.

    Returns:
        str: Especificação de taxa no formato aceito pelo SlowAPI (ex.: ``"60/minute"``).
    """
    return settings.rate_limit_predict
