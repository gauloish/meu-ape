"""Testes unitários para as funções e limitadores de requisição (Rate Limiter)."""

from unittest.mock import MagicMock

from src.config import settings
from src.rate_limiter import (
    get_rate_limit_batch,
    get_rate_limit_default,
    get_remote_address_or_api_key,
)


def test_get_remote_address_or_api_key_with_valid_headers():
    """Valida buckets dedicados apenas para chaves M2M válidas (ml e app)."""
    req_ml = MagicMock()
    req_ml.headers.get.return_value = settings.geo_api_key_ml
    assert get_remote_address_or_api_key(req_ml) == "tier:ml"

    req_app = MagicMock()
    req_app.headers.get.return_value = settings.geo_api_key_app
    assert get_remote_address_or_api_key(req_app) == "tier:app"


def test_get_remote_address_or_api_key_invalid_key_falls_back_to_ip(monkeypatch):
    """Chaves arbitrárias inválidas devem recair no IP para evitar bypass e exaustão de memória."""
    request = MagicMock()
    request.headers.get.return_value = "chave_arbitraria_invalida"
    monkeypatch.setattr("src.rate_limiter.get_remote_address", lambda req: "10.0.0.5")

    assert get_remote_address_or_api_key(request) == "ip:10.0.0.5"


def test_get_remote_address_or_api_key_fallback_ip(monkeypatch):
    """Valida fallback para IP do cliente quando X-API-Key não é informada."""
    request = MagicMock()
    request.headers.get.return_value = None
    monkeypatch.setattr(
        "src.rate_limiter.get_remote_address", lambda req: "192.168.1.100"
    )

    identifier = get_remote_address_or_api_key(request)
    assert identifier == "ip:192.168.1.100"


def test_get_rate_limit_default_tier_resolution():
    """Valida resolução de limites unitários dinamicamente para perfis ML e APP."""
    assert get_rate_limit_default("tier:ml") == settings.rate_limit_ml_default
    assert (
        get_rate_limit_default(f"key:{settings.geo_api_key_ml}")
        == settings.rate_limit_ml_default
    )
    assert get_rate_limit_default("tier:app") == settings.rate_limit_app_default
    assert get_rate_limit_default("ip:127.0.0.1") == settings.rate_limit_app_default


def test_get_rate_limit_batch_tier_resolution():
    """Valida resolução de limites em lote dinamicamente para perfis ML e APP."""
    assert get_rate_limit_batch("tier:ml") == settings.rate_limit_ml_batch
    assert (
        get_rate_limit_batch(f"key:{settings.geo_api_key_ml}")
        == settings.rate_limit_ml_batch
    )
    assert get_rate_limit_batch("tier:app") == settings.rate_limit_app_batch
    assert get_rate_limit_batch("ip:127.0.0.1") == settings.rate_limit_app_batch
