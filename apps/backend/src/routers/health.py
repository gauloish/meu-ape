"""Roteador para verificação de saúde e prontidão da aplicação (Health Check)."""

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse

from src.schemas import HealthResponse

router = APIRouter(tags=["Health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Verificação de integridade e prontidão da API",
)
def health_check(request: Request) -> HealthResponse | JSONResponse:
    """Retorna o status de prontidão da API e a disponibilidade do modelo de ML.

    Quando o modelo não está carregado em memória, responde com ``HTTP 503`` e
    ``status="degraded"`` para sinalizar orquestradores e balanceadores de carga.

    Args:
        request (Request): Requisição HTTP FastAPI.

    Returns:
        HealthResponse | JSONResponse: ``HTTP 200`` se pronto ou ``HTTP 503`` se degradado.
    """
    model_loaded = getattr(request.app.state, "model", None) is not None
    if not model_loaded:
        degraded = HealthResponse(status="degraded", model_loaded=False)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=degraded.model_dump(),
        )
    return HealthResponse(
        status="healthy",
        model_loaded=True,
    )
