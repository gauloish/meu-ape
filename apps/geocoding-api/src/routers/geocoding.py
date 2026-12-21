"""Roteador HTTP de geocodificação direta e reversa (unitária e em lote) com cache."""

import asyncio
import json
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.database.models import GeocodingCache, ReverseGeocodingCache
from src.database.repositories import (
    GeocodingRepository,
    ReverseGeocodingRepository,
    normalize_address,
)
from src.dependencies import get_db, get_http_client
from src.rate_limiter import get_rate_limit_batch, get_rate_limit_default, limiter
from src.schemas import (
    BatchGeocodingRequest,
    BatchGeocodingResponse,
    BatchReverseGeocodingRequest,
    BatchReverseGeocodingResponse,
    CoordinateRequest,
    GeocodingData,
    GeocodingResponse,
    ReverseGeocodingResponse,
    ReverseGeocodingResult,
)
from src.security import verify_api_key

router = APIRouter(
    prefix="/geocoding",
    tags=["Geocoding"],
    dependencies=[Depends(verify_api_key)],
)


@router.get(
    "/search",
    response_model=GeocodingResponse,
    summary="Busca coordenadas por endereço (com cache no PostgreSQL)",
)
@limiter.limit(get_rate_limit_default)
async def search_address(
    request: Request,
    address: Annotated[
        str, Query(min_length=1, description="Endereço completo para buscar")
    ],
    db: Annotated[AsyncSession, Depends(get_db)],
    client: Annotated[httpx.AsyncClient, Depends(get_http_client)],
) -> GeocodingResponse:
    """Resolve coordenadas geográficas para um único endereço usando estratégia cache-first.

    Args:
        request (Request): Requisição HTTP FastAPI (usada pelo rate limiter).
        address (str): Endereço textual não vazio a ser geocodificado.
        db (AsyncSession): Sessão assíncrona do PostgreSQL.
        client (httpx.AsyncClient): Cliente HTTP compartilhado para o Nominatim.

    Returns:
        GeocodingResponse: Coordenadas resolvidas com indicação da origem (cache ou nominatim).

    Raises:
        HTTPException: 422 se o endereço for vazio/em branco; 404 se não localizado;
            502 se o servidor Nominatim falhar ou retornar erro HTTP.
    """
    cleaned_address = address.strip()
    if not cleaned_address:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="O endereço informado não pode estar vazio.",
        )

    repo = GeocodingRepository(db)

    # 1. Consulta o cache no PostgreSQL
    try:
        cached_address = await repo.get(cleaned_address)
        if cached_address:
            logger.info(f"Cache HIT para o endereço: '{cleaned_address}'")
            return GeocodingResponse(
                source="cache",
                data=GeocodingData(
                    place_id=cached_address.place_id,
                    address=address,
                    latitude=cached_address.latitude,
                    longitude=cached_address.longitude,
                    formatted_address=cached_address.formatted_address,
                ),
            )
    except Exception as e:  # noqa: BLE001
        logger.error(f"Erro ao consultar o cache para '{cleaned_address}': {e}")

    # 2. Cache MISS — Consulta o Nominatim
    logger.info(f"Cache MISS. Buscando '{cleaned_address}' no Nominatim...")
    try:
        response = await client.get(
            f"{settings.nominatim_url}/search",
            params={
                "q": cleaned_address,
                "format": "json",
                "addressdetails": 1,
                "limit": 1,
            },
        )
        response.raise_for_status()
        data = response.json()

        if not data:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Endereço não encontrado no mapa.",
            )

        first_result = data[0]
        lat_val = float(first_result["lat"])
        lon_val = float(first_result["lon"])
        place_id_str = str(first_result["place_id"])
        formatted_addr = first_result.get("display_name", address)

        # 3. Salva no cache com upsert
        new_cache = GeocodingCache(
            address=cleaned_address,
            latitude=lat_val,
            longitude=lon_val,
            formatted_address=formatted_addr,
            place_id=place_id_str,
        )

        try:
            await repo.add(new_cache, auto_commit=True)
            logger.info(f"Novo endereço salvo no cache: '{cleaned_address}'")
        except Exception as e:  # noqa: BLE001
            logger.error(f"Não foi possível salvar no cache: {e}")

        return GeocodingResponse(
            source="nominatim",
            data=GeocodingData(
                place_id=place_id_str,
                address=address,
                latitude=lat_val,
                longitude=lon_val,
                formatted_address=formatted_addr,
            ),
        )

    except HTTPException:
        raise
    except (httpx.RequestError, httpx.HTTPStatusError, ValueError, KeyError) as exc:
        logger.error(
            f"Erro de comunicação com o Nominatim ao buscar '{cleaned_address}': {exc}"
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Serviço de geocodificação indisponível.",
        ) from exc


@router.post(
    "/search/batch",
    response_model=BatchGeocodingResponse,
    summary="Busca coordenadas para múltiplos endereços em lote (Concorrente com Cache)",
)
@limiter.limit(get_rate_limit_batch)
async def batch_search_address(
    request: Request,
    body: BatchGeocodingRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    client: Annotated[httpx.AsyncClient, Depends(get_http_client)],
) -> BatchGeocodingResponse:
    """Resolve coordenadas em lote com desduplicação normalizada, cache e concorrência limitada.

    Args:
        request (Request): Requisição HTTP FastAPI.
        body (BatchGeocodingRequest): Lista de 1 a 100 endereços.
        db (AsyncSession): Sessão assíncrona do PostgreSQL.
        client (httpx.AsyncClient): Cliente HTTP compartilhado para o Nominatim.

    Returns:
        BatchGeocodingResponse: Resultados na mesma ordem da lista enviada.
    """
    repo = GeocodingRepository(db)
    resolved_by_norm: dict[str, tuple[str, GeocodingCache]] = {}
    addresses_to_fetch: dict[str, str] = {}

    # Desduplica pela forma normalizada para evitar consultas repetidas ao Nominatim
    unique_by_norm: dict[str, str] = {}
    for addr in body.addresses:
        norm_key = normalize_address(addr)
        if norm_key and norm_key not in unique_by_norm:
            unique_by_norm[norm_key] = addr.strip()

    # 1. Consulta o cache em lote
    try:
        cache_map = await repo.get_many(unique_by_norm.values())
    except Exception as e:  # noqa: BLE001
        logger.error(f"Erro ao consultar lote no cache: {e}")
        cache_map = {}

    for norm_key, raw_addr in unique_by_norm.items():
        if norm_key in cache_map:
            resolved_by_norm[norm_key] = ("cache", cache_map[norm_key])
        else:
            addresses_to_fetch[norm_key] = raw_addr

    # 2. Busca endereços restantes concorrentemente no Nominatim
    if addresses_to_fetch:
        logger.info(
            f"Processando {len(addresses_to_fetch)} endereços de forma concorrente no Nominatim..."
        )
        semaphore = asyncio.Semaphore(10)
        new_caches_to_save: list[GeocodingCache] = []

        async def fetch_address(norm_key: str, addr: str) -> tuple[str, dict | None]:
            async with semaphore:
                try:
                    res = await client.get(
                        f"{settings.nominatim_url}/search",
                        params={
                            "q": addr,
                            "format": "json",
                            "addressdetails": 1,
                            "limit": 1,
                        },
                    )
                    res.raise_for_status()
                    data = res.json()
                    if data:
                        return norm_key, data[0]
                except Exception as e:  # noqa: BLE001
                    logger.error(f"Erro ao buscar endereço em lote '{addr}': {e}")
                return norm_key, None

        tasks = [
            fetch_address(norm_key, addr)
            for norm_key, addr in addresses_to_fetch.items()
        ]
        fetched_results = await asyncio.gather(*tasks)

        for norm_key, result_data in fetched_results:
            if result_data:
                addr = addresses_to_fetch[norm_key]
                lat_val = float(result_data["lat"])
                lon_val = float(result_data["lon"])
                place_id_str = str(result_data["place_id"])
                formatted_addr = result_data.get("display_name", addr)

                cache_entry = GeocodingCache(
                    address=norm_key,
                    latitude=lat_val,
                    longitude=lon_val,
                    formatted_address=formatted_addr,
                    place_id=place_id_str,
                )
                resolved_by_norm[norm_key] = ("nominatim", cache_entry)
                new_caches_to_save.append(cache_entry)

        # 3. Salva novos resultados no cache de forma atômica/upsert
        if new_caches_to_save:
            try:
                await repo.add_many(new_caches_to_save, auto_commit=True)
                logger.info(
                    f"{len(new_caches_to_save)} novos endereços salvos no cache em lote."
                )
            except Exception as e:  # noqa: BLE001
                logger.error(f"Erro ao salvar lote de endereços no cache: {e}")

    # Reorganiza os resultados mantendo a ordem original da requisição (incluindo duplicados)
    ordered_results: list[GeocodingResponse] = []
    for addr in body.addresses:
        norm_key = normalize_address(addr)
        if norm_key in resolved_by_norm:
            source, cached = resolved_by_norm[norm_key]
            ordered_results.append(
                GeocodingResponse(
                    source=source,
                    data=GeocodingData(
                        place_id=cached.place_id,
                        address=addr,
                        latitude=cached.latitude,
                        longitude=cached.longitude,
                        formatted_address=cached.formatted_address,
                    ),
                )
            )
        else:
            ordered_results.append(GeocodingResponse(source="error", data=None))

    return BatchGeocodingResponse(results=ordered_results)


@router.get(
    "/reverse",
    response_model=ReverseGeocodingResponse,
    summary="Busca endereço a partir de Latitude e Longitude (com cache)",
)
@limiter.limit(get_rate_limit_default)
async def reverse_geocode(
    request: Request,
    lat: Annotated[float, Query(description="Latitude", ge=-90.0, le=90.0)],
    lon: Annotated[float, Query(description="Longitude", ge=-180.0, le=180.0)],
    db: Annotated[AsyncSession, Depends(get_db)],
    client: Annotated[httpx.AsyncClient, Depends(get_http_client)],
) -> ReverseGeocodingResponse:
    """Resolve o endereço correspondente a um par de coordenadas geográficas.

    Args:
        request (Request): Requisição HTTP FastAPI.
        lat (float): Latitude entre -90.0 e 90.0.
        lon (float): Longitude entre -180.0 e 180.0.
        db (AsyncSession): Sessão assíncrona do PostgreSQL.
        client (httpx.AsyncClient): Cliente HTTP compartilhado para o Nominatim.

    Returns:
        ReverseGeocodingResponse: Endereço resolvido com indicação da origem.

    Raises:
        HTTPException: 404 se nenhum endereço for localizado; 502 em falha do Nominatim.
    """
    logger.info(f"Reverse geocoding requisitado para Lat: {lat}, Lon: {lon}")
    rev_repo = ReverseGeocodingRepository(db)

    # 1. Verifica cache no PostgreSQL
    try:
        cached = await rev_repo.get(lat, lon)
        if cached:
            logger.info(f"Reverse cache HIT para Lat: {lat}, Lon: {lon}")
            return ReverseGeocodingResponse(source="cache", data=cached.get_data())
    except Exception as e:  # noqa: BLE001
        logger.error(f"Erro ao consultar cache de reverse geocoding: {e}")

    # 2. Cache MISS — Consulta o Nominatim
    try:
        response = await client.get(
            f"{settings.nominatim_url}/reverse",
            params={"lat": lat, "lon": lon, "format": "json"},
        )
        response.raise_for_status()
        data = response.json()

        if "error" in data:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Nenhum endereço encontrado para essas coordenadas.",
            )

        # 3. Salva no cache
        key = ReverseGeocodingCache.make_key(lat, lon)
        new_cache = ReverseGeocodingCache(
            coord_key=key,
            latitude=lat,
            longitude=lon,
            raw_data_json=json.dumps(data),
        )
        try:
            await rev_repo.add(new_cache, auto_commit=True)
            logger.info(
                f"Novo reverse geocode salvo no cache para Lat: {lat}, Lon: {lon}"
            )
        except Exception as e:  # noqa: BLE001
            logger.error(f"Erro ao salvar reverse cache no banco: {e}")

        return ReverseGeocodingResponse(source="nominatim", data=data)

    except HTTPException:
        raise
    except (httpx.RequestError, httpx.HTTPStatusError, ValueError) as exc:
        logger.error(f"Erro de comunicação com o Nominatim no reverse geocoding: {exc}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Serviço de geocodificação indisponível.",
        ) from exc


@router.post(
    "/reverse/batch",
    response_model=BatchReverseGeocodingResponse,
    summary="Busca endereços a partir de múltiplas coordenadas em lote (Concorrente com Cache)",
)
@limiter.limit(get_rate_limit_batch)
async def batch_reverse_geocode(
    request: Request,
    body: BatchReverseGeocodingRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    client: Annotated[httpx.AsyncClient, Depends(get_http_client)],
) -> BatchReverseGeocodingResponse:
    """Resolve endereços em lote para múltiplas coordenadas com desduplicação e cache.

    Args:
        request (Request): Requisição HTTP FastAPI.
        body (BatchReverseGeocodingRequest): Lista de 1 a 100 pares de coordenadas.
        db (AsyncSession): Sessão assíncrona do PostgreSQL.
        client (httpx.AsyncClient): Cliente HTTP compartilhado para o Nominatim.

    Returns:
        BatchReverseGeocodingResponse: Resultados na ordem original das coordenadas.
    """
    if not body.coordinates:
        return BatchReverseGeocodingResponse(results=[])

    rev_repo = ReverseGeocodingRepository(db)
    resolved_by_key: dict[str, tuple[str, dict | None]] = {}
    coords_to_fetch: dict[str, CoordinateRequest] = {}

    coord_tuples = [(c.latitude, c.longitude) for c in body.coordinates]

    # 1. Consulta cache em lote
    try:
        cache_map = await rev_repo.get_many(coord_tuples)
    except Exception as e:  # noqa: BLE001
        logger.error(f"Erro ao buscar lote no cache de reverse: {e}")
        cache_map = {}

    for coord in body.coordinates:
        key = ReverseGeocodingCache.make_key(coord.latitude, coord.longitude)
        if key in cache_map:
            resolved_by_key[key] = ("cache", cache_map[key].get_data())
        elif key not in coords_to_fetch:
            coords_to_fetch[key] = coord

    # 2. Busca coordenadas faltantes únicas no Nominatim de forma concorrente
    if coords_to_fetch:
        logger.info(
            f"Processando {len(coords_to_fetch)} coordenadas únicas em lote no Nominatim..."
        )
        semaphore = asyncio.Semaphore(10)
        new_caches_to_save: list[ReverseGeocodingCache] = []

        async def fetch_reverse(
            key: str,
            c: CoordinateRequest,
        ) -> tuple[str, CoordinateRequest, dict | None]:
            async with semaphore:
                try:
                    res = await client.get(
                        f"{settings.nominatim_url}/reverse",
                        params={
                            "lat": c.latitude,
                            "lon": c.longitude,
                            "format": "json",
                        },
                    )
                    res.raise_for_status()
                    data = res.json()
                    if "error" not in data:
                        return key, c, data
                except Exception as e:  # noqa: BLE001
                    logger.error(
                        f"Erro ao buscar reverse para ({c.latitude}, {c.longitude}): {e}"
                    )
                return key, c, None

        tasks = [fetch_reverse(key, c) for key, c in coords_to_fetch.items()]
        fetched_results = await asyncio.gather(*tasks)

        for key, coord_req, result_data in fetched_results:
            if result_data:
                resolved_by_key[key] = ("nominatim", result_data)
                new_caches_to_save.append(
                    ReverseGeocodingCache(
                        coord_key=key,
                        latitude=coord_req.latitude,
                        longitude=coord_req.longitude,
                        raw_data_json=json.dumps(result_data),
                    )
                )
            else:
                resolved_by_key[key] = ("error", None)

        # 3. Salva no cache os novos itens
        if new_caches_to_save:
            try:
                await rev_repo.add_many(new_caches_to_save, auto_commit=True)
                logger.info(
                    f"{len(new_caches_to_save)} novas coordenadas salvas no cache reverse em lote."
                )
            except Exception as e:  # noqa: BLE001
                logger.error(f"Erro ao salvar lote de reverse no cache: {e}")

    # Reorganiza os resultados na ordem original das requisições
    ordered_results = [
        ReverseGeocodingResult(
            query=c,
            source=resolved_by_key.get(
                ReverseGeocodingCache.make_key(c.latitude, c.longitude),
                ("error", None),
            )[0],
            data=resolved_by_key.get(
                ReverseGeocodingCache.make_key(c.latitude, c.longitude),
                ("error", None),
            )[1],
        )
        for c in body.coordinates
    ]

    return BatchReverseGeocodingResponse(results=ordered_results)
