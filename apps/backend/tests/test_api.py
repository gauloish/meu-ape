"""Testes automatizados dos endpoints HTTP e contratos de API do Backend."""

from unittest.mock import MagicMock

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from src.main import app
from src.routers.prediction import request_to_dataframe
from src.schemas import InferenceRequest


def get_sample_payload() -> dict:
    """Retorna um payload de exemplo válido para o InferenceRequest."""
    return {
        "tipo_imovel": "apartamento",
        "condominio": 650,
        "area_m2": 85,
        "quartos": 3,
        "banheiros": 2,
        "vagas": 2,
        "piscina": True,
        "academia": True,
        "latitude": -16.68,
        "longitude": -49.25,
    }


def test_request_to_dataframe():
    """Garante que o schema Pydantic é convertido corretamente em um pandas DataFrame."""
    payload_data = get_sample_payload()
    request = InferenceRequest(**payload_data)
    df = request_to_dataframe(request)

    assert isinstance(df, pd.DataFrame)
    assert df.shape[0] == 1
    assert "area_m2" in df.columns
    assert "quartos" in df.columns
    assert "tipo_imovel" in df.columns
    assert df["area_m2"].iloc[0] == 85
    assert df["quartos"].iloc[0] == 3


def test_health_check_endpoint(client: TestClient):
    """Testa a rota GET /health quando o modelo não está carregado (503 degraded)."""
    response = client.get("/health")
    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "degraded"
    assert data["model_loaded"] is False


def test_health_check_endpoint_model_loaded(client: TestClient):
    """Testa GET /health quando o modelo de ML está carregado em memória."""
    app.state.model = MagicMock()
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["model_loaded"] is True
    app.state.model = None


def test_health_check_endpoint_model_not_loaded(client: TestClient):
    """Testa GET /health retornando 503 quando o modelo de ML não está carregado."""
    app.state.model = None
    response = client.get("/health")
    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "degraded"
    assert data["model_loaded"] is False


def test_predict_endpoint_model_unavailable(client: TestClient):
    """Garante que a rota /predict retorna 503 se o modelo não estiver em memória."""
    app.state.model = None
    response = client.post("/predict", json=get_sample_payload())
    assert response.status_code == 503
    assert "não está carregado" in response.json()["detail"]


def test_predict_endpoint_successful(client: TestClient):
    """Testa a rota /predict quando o modelo está carregado em memória."""
    mock_model = MagicMock()
    mock_model.predict.return_value = np.array([1250000.0])

    app.state.model = mock_model

    response = client.post("/predict", json=get_sample_payload())

    assert response.status_code == 200
    data = response.json()
    assert data["estimated_price"] == 1250000.0
    assert data["currency"] == "BRL"
    mock_model.predict.assert_called_once()
    app.state.model = None


def test_predict_endpoint_with_all_features(
    client: TestClient, valid_payload_all_features: dict
):
    """Testa a rota /predict com todas as 28 variáveis booleanas e coordenadas geográficas."""
    mock_model = MagicMock()
    mock_model.predict.return_value = np.array([2450000.0])
    app.state.model = mock_model

    response = client.post("/predict", json=valid_payload_all_features)

    assert response.status_code == 200
    data = response.json()
    assert data["estimated_price"] == 2450000.0
    assert data["currency"] == "BRL"
    app.state.model = None


def test_predict_endpoint_model_inference_exception(client: TestClient):
    """Testa se a rota /predict retorna 500 sanitizado sem vazar detalhes internos."""
    mock_model = MagicMock()
    mock_model.predict.side_effect = RuntimeError("Erro interno sensivel XGBoost")
    app.state.model = mock_model

    response = client.post("/predict", json=get_sample_payload())

    assert response.status_code == 500
    data = response.json()
    assert data["detail"] == "Falha interna ao processar a inferência do modelo."
    assert "sensivel" not in data["detail"]
    app.state.model = None


def test_predict_endpoint_real_ml_core_pipeline_integration(
    client: TestClient, valid_payload_minimal: dict
):
    """Testa integração real ponta a ponta entre InferenceRequest e pipeline treinado do ml-core."""
    from ml_core.pipelines import create_training_pipeline, get_feature_groups

    rng = np.random.default_rng(42)
    n_samples = 24
    rows = []
    for i in range(n_samples):
        base = InferenceRequest(
            tipo_imovel="apartamento" if i % 2 == 0 else "casa",
            condominio=float(rng.uniform(0, 1500)),
            area_m2=float(rng.uniform(40, 250)),
            quartos=int(rng.integers(1, 5)),
            banheiros=int(rng.integers(1, 4)),
            vagas=int(rng.integers(0, 4)),
            piscina=bool(i % 2 == 0),
            latitude=float(rng.uniform(-16.75, -16.65)),
            longitude=float(rng.uniform(-49.30, -49.20)),
        )
        rows.append(request_to_dataframe(base))

    X_train = pd.concat(rows, ignore_index=True)
    y_train = pd.Series(150_000.0 + 4500.0 * X_train["area_m2"], name="preco")
    groups = get_feature_groups(X_train)
    pipeline = create_training_pipeline(
        feature_groups=groups,
        n_estimators=10,
        max_depth=3,
        random_state=42,
    )
    pipeline.fit(X_train, y_train)
    app.state.model = pipeline

    try:
        # Com coordenadas
        resp_coords = client.post("/predict", json=get_sample_payload())
        assert resp_coords.status_code == 200
        assert resp_coords.json()["estimated_price"] > 0

        # Sem coordenadas (null JSON)
        payload_null_coords = {
            **valid_payload_minimal,
            "latitude": None,
            "longitude": None,
        }
        resp_null = client.post("/predict", json=payload_null_coords)
        assert resp_null.status_code == 200
        assert resp_null.json()["estimated_price"] > 0
    finally:
        app.state.model = None


def test_predict_endpoint_validation_error(client: TestClient):
    """Garante retorno de erro 422 caso os campos obrigatórios sejam inválidos ou ausentes."""
    app.state.model = MagicMock()

    # Envia payload vazio
    response = client.post("/predict", json={})
    assert response.status_code == 422

    # Envia tipo_imovel inválido
    invalid_payload = get_sample_payload()
    invalid_payload["tipo_imovel"] = "invalido_inexistente"
    response = client.post("/predict", json=invalid_payload)
    assert response.status_code == 422
    app.state.model = None


def test_predict_endpoint_boundary_coordinates(client: TestClient):
    """Garante aceitação de coordenadas nos limites exatos do bounding box de Goiânia."""
    mock_model = MagicMock()
    mock_model.predict.return_value = np.array([500000.0])
    app.state.model = mock_model

    payload = get_sample_payload()
    payload["latitude"] = -16.85  # MIN_LATITUDE
    payload["longitude"] = -49.45  # MIN_LONGITUDE

    response = client.post("/predict", json=payload)
    assert response.status_code == 200
    app.state.model = None


def test_predict_endpoint_out_of_bounds_coordinates(client: TestClient):
    """Garante retorno de erro 422 para coordenadas fora do município de Goiânia."""
    app.state.model = MagicMock()

    payload = get_sample_payload()
    payload["latitude"] = -23.55  # São Paulo (fora de Goiânia)
    response = client.post("/predict", json=payload)
    assert response.status_code == 422

    payload["latitude"] = -16.68
    payload["longitude"] = -46.63  # Fora de Goiânia
    response = client.post("/predict", json=payload)
    assert response.status_code == 422
    app.state.model = None


def test_predict_endpoint_negative_numeric_values(client: TestClient):
    """Garante retorno de erro 422 para valores numéricos negativos ou fora dos limites."""
    app.state.model = MagicMock()

    payload = get_sample_payload()
    payload["condominio"] = -10
    response = client.post("/predict", json=payload)
    assert response.status_code == 422

    payload = get_sample_payload()
    payload["area_m2"] = 15  # Abaixo do limite ge=20
    response = client.post("/predict", json=payload)
    assert response.status_code == 422

    payload = get_sample_payload()
    payload["quartos"] = 9  # Acima do limite le=8
    response = client.post("/predict", json=payload)
    assert response.status_code == 422
    app.state.model = None


def test_docs_endpoint(client: TestClient):
    """Valida disponibilidade da documentação interativa OpenAPI/Swagger UI."""
    response = client.get("/docs")
    assert response.status_code == 200
    assert "swagger" in response.text.lower() or "openapi" in response.text.lower()


def test_openapi_schema_endpoint(client: TestClient):
    """Valida disponibilidade do schema OpenAPI JSON da aplicação."""
    response = client.get("/openapi.json")
    assert response.status_code == 200
    data = response.json()
    assert "paths" in data
    assert "/health" in data["paths"]
    assert "/predict" in data["paths"]


def test_cors_preflight_request(client: TestClient):
    """Valida comportamento seguro do middleware CORS sem credenciais em origem wildcard."""
    response = client.options(
        "/predict",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert response.status_code == 200
    assert "access-control-allow-origin" in response.headers
    assert response.headers.get("access-control-allow-credentials") != "true"


def test_predict_endpoint_enforces_rate_limit(client: TestClient, monkeypatch):
    """Garante retorno HTTP 429 quando o limite de taxa em POST /predict é excedido."""
    from src.config import settings

    monkeypatch.setattr(settings, "rate_limit_predict", "2/minute")
    mock_model = MagicMock()
    mock_model.predict.return_value = np.array([750000.0])
    app.state.model = mock_model

    try:
        r1 = client.post("/predict", json=get_sample_payload())
        r2 = client.post("/predict", json=get_sample_payload())
        r3 = client.post("/predict", json=get_sample_payload())

        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r3.status_code == 429
    finally:
        app.state.model = None


def test_predict_endpoint_accepts_decimal_area_and_condominio(client: TestClient):
    """Valida envio de valores decimais em area_m2 e condominio via HTTP."""
    mock_model = MagicMock()
    mock_model.predict.return_value = np.array([520000.0])
    app.state.model = mock_model

    payload = get_sample_payload()
    payload["area_m2"] = 68.5
    payload["condominio"] = 420.75

    try:
        response = client.post("/predict", json=payload)
        assert response.status_code == 200
        assert response.json()["estimated_price"] == 520000.0
    finally:
        app.state.model = None
