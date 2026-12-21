"""Testes unitários para o roteador de integridade (routers/health.py)."""

import json
from unittest.mock import MagicMock

from fastapi import Request, status
from fastapi.responses import JSONResponse

from src.routers.health import health_check
from src.schemas import HealthResponse


def test_health_check_function_when_model_loaded():
    """Valida retorno HTTP 200 da função health_check quando o modelo está carregado."""
    mock_request = MagicMock(spec=Request)
    mock_request.app.state.model = MagicMock()

    response = health_check(mock_request)

    assert isinstance(response, HealthResponse)
    assert response.status == "healthy"
    assert response.model_loaded is True


def test_health_check_function_when_model_is_none():
    """Valida retorno HTTP 503 e status 'degraded' quando o modelo é None."""
    mock_request = MagicMock(spec=Request)
    mock_request.app.state.model = None

    response = health_check(mock_request)

    assert isinstance(response, JSONResponse)
    assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    payload = json.loads(bytes(response.body).decode("utf-8"))
    assert payload == {"status": "degraded", "model_loaded": False}


def test_health_check_function_when_model_attribute_absent():
    """Valida retorno HTTP 503 quando o atributo model não existe no estado."""
    mock_request = MagicMock(spec=Request)
    del mock_request.app.state.model

    response = health_check(mock_request)

    assert isinstance(response, JSONResponse)
    assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    payload = json.loads(bytes(response.body).decode("utf-8"))
    assert payload == {"status": "degraded", "model_loaded": False}
