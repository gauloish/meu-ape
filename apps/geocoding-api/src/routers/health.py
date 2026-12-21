"""Roteador de verificação de saúde operacional da Geocoding API."""

from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from loguru import logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.dependencies import get_db, get_http_client
from src.schemas import HealthResponse

router = APIRouter(tags=["Health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    status_code=status.HTTP_200_OK,
    summary="Verifica se a API e suas dependências estão ativas",
)
async def health_check(
    db: Annotated[AsyncSession, Depends(get_db)],
    client: Annotated[httpx.AsyncClient, Depends(get_http_client)],
) -> HealthResponse | JSONResponse:
    """Executa diagnóstico ativo da API, do PostgreSQL e do servidor Nominatim.

    Args:
        db (AsyncSession): Sessão assíncrona do banco de dados de cache.
        client (httpx.AsyncClient): Cliente HTTP compartilhado para o Nominatim.

    Returns:
        HealthResponse | JSONResponse: Status 200 quando todas as dependências respondem,
            ou ``JSONResponse`` com status 503 em caso de degradação/indisponibilidade.
    """
    db_healthy = False
    nominatim_healthy = False

    # Check Database
    try:
        res = await db.execute(text("SELECT 1"))
        if res.scalar() == 1:
            db_healthy = True
    except Exception as e:  # noqa: BLE001
        logger.error(f"Health check DB error: {e}")

    # Check Nominatim
    try:
        resp = await client.get(
            f"{settings.nominatim_url}/status",
            params={"format": "json"},
            timeout=3.0,
        )
        if resp.status_code == 200:
            nominatim_healthy = True
        else:
            # Fallback check search if status endpoint is not present
            resp_fallback = await client.get(
                f"{settings.nominatim_url}/search",
                params={"q": "Goiânia", "format": "json", "limit": 1},
                timeout=3.0,
            )
            if resp_fallback.status_code == 200:
                nominatim_healthy = True
    except Exception as e:  # noqa: BLE001
        logger.error(f"Health check Nominatim error: {e}")

    overall_status = (
        "online"
        if (db_healthy and nominatim_healthy)
        else "degraded"
        if (db_healthy or nominatim_healthy)
        else "offline"
    )
    msg = (
        "Todos os serviços operacionais."
        if overall_status == "online"
        else "Uma ou mais dependências estão indisponíveis."
    )

    health_data = HealthResponse(
        status=overall_status,
        message=msg,
        database=db_healthy,
        nominatim=nominatim_healthy,
    )

    if not db_healthy or not nominatim_healthy:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=health_data.model_dump(),
        )

    return health_data
