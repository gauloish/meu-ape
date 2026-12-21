"""Cliente HTTP assíncrono e síncrono para consumo da API interna de Geocodificação."""

import asyncio
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from types import TracebackType
from typing import Any, Self

import httpx
from loguru import logger
from tenacity import (
    AsyncRetrying,
    RetryCallState,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from geocoding_client.config import ClientSettings
from geocoding_client.config import settings as default_settings
from geocoding_client.exceptions import (
    AddressNotFound,
    AuthenticationError,
    GeoAPIError,
    HTTPConnectionError,
    RateLimitExceeded,
    ServerError,
)
from geocoding_client.schemas import (
    BatchGeocodingRequest,
    BatchGeocodingResponse,
    BatchReverseGeocodingRequest,
    BatchReverseGeocodingResponse,
    CoordinateRequest,
    GeocodingResponse,
    HealthResponse,
    ReverseGeocodingResponse,
    ReverseGeocodingResult,
)


def _parse_retry_after(header_value: str | None) -> float | None:
    """Converte o cabeçalho HTTP ``Retry-After`` (segundos ou HTTP-date) em segundos.

    Args:
        header_value (str | None): Valor bruto do cabeçalho ``Retry-After``.

    Returns:
        float | None: Tempo de espera em segundos (não negativo) ou ``None`` se ausente/inválido.
    """
    if not header_value:
        return None

    cleaned = header_value.strip()
    try:
        return max(0.0, float(cleaned))
    except ValueError:
        pass

    try:
        dt = parsedate_to_datetime(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        delta = (dt - datetime.now(UTC)).total_seconds()
        return max(0.0, delta)
    except (TypeError, ValueError):
        return None


class GeocodingClient:
    """Cliente HTTP assíncrono e síncrono para consumo da API interna de Geocodificação.

    Fornece interface para geocodificação direta, reversa e operações em lote (batch),
    com suporte nativo a autenticação M2M via cabeçalho ``X-API-Key`` e resiliência
    a limites de taxa (Rate Limit) através de Exponential Backoff.

    Attributes:
        settings (ClientSettings): Instância isolada de configurações do cliente.
        base_url (str): URL base da API de Geocodificação.
        api_key (str): Chave de autenticação M2M utilizada nas requisições.

    Example:
        >>> async with GeocodingClient() as client:
        ...     res = await client.geocode("Avenida Anhanguera, Goiânia")
        ...     print(res.data.latitude, res.data.longitude)
    """

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        settings: ClientSettings | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        """Inicializa a instância do GeocodingClient.

        Args:
            base_url (str | None, optional): URL base da API (ex: ``'http://localhost:8002'``).
                Se omitido, utiliza o valor da variável de ambiente ``GEO_API_URL``.
            api_key (str | None, optional): Chave M2M enviada no cabeçalho ``X-API-Key``.
                Se omitido, utiliza o valor da variável de ambiente ``GEO_API_KEY``.
            settings (ClientSettings | None, optional): Instância customizada de configurações.
            http_client (httpx.AsyncClient | None, optional): Cliente HTTP assíncrono customizado.
                Caso seja fornecido, o ciclo de vida do cliente será mantido externamente.
        """
        self.settings = (
            settings.model_copy() if settings else default_settings.model_copy()
        )
        self.base_url = (base_url or self.settings.geo_api_url).rstrip("/")
        self.api_key = api_key or self.settings.geo_api_key

        self._headers = {
            "X-API-Key": self.api_key,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

        self._external_client = http_client is not None
        self._http_client = http_client or self._create_http_client()

    def _create_http_client(self) -> httpx.AsyncClient:
        """Instancia um novo ``httpx.AsyncClient`` configurado para a sessão interna.

        Returns:
            httpx.AsyncClient: Cliente HTTP assíncrono pronto para uso.
        """
        return httpx.AsyncClient(
            base_url=self.base_url,
            headers=self._headers,
            timeout=httpx.Timeout(self.settings.timeout),
        )

    def _ensure_http_client(self) -> httpx.AsyncClient:
        """Garante um ``httpx.AsyncClient`` aberto, recriando-o se a sessão interna foi fechada.

        Returns:
            httpx.AsyncClient: Cliente HTTP assíncrono ativo.
        """
        if not self._external_client and self._http_client.is_closed:
            self._http_client = self._create_http_client()
        return self._http_client

    async def __aenter__(self) -> Self:
        """Entra no contexto assíncrono do cliente."""
        self._ensure_http_client()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Encerra o contexto assíncrono fechando as conexões HTTP."""
        await self.close()

    def __enter__(self) -> Self:
        """Entra no contexto síncrono do cliente."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Encerra o contexto síncrono garantindo o fechamento da sessão interna."""
        self.close_sync()

    async def close(self) -> None:
        """Encerra a sessão do cliente HTTP assíncrono interno.

        Se o cliente HTTP foi fornecido externamente na inicialização, esta função
        não encerrará a sessão externa.
        """
        if not self._external_client and not self._http_client.is_closed:
            await self._http_client.aclose()

    def close_sync(self) -> None:
        """Encerra a sessão interna de forma segura em contextos síncronos."""
        if not self._external_client and not self._http_client.is_closed:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                asyncio.run(self.close())

    def _handle_response_error(self, response: httpx.Response) -> None:
        """Mapeia os códigos de status HTTP de erro para exceções fortemente tipadas.

        Args:
            response (httpx.Response): Objeto de resposta HTTP retornado pelo servidor.

        Raises:
            AuthenticationError: Se o código de status for 401 (API Key inválida/ausente).
            AddressNotFound: Se o código de status for 404 (Endereço não localizado).
            RateLimitExceeded: Se o código de status for 429 (Limite de requisições excedido).
            ServerError: Se o código de status for 500, 502, 503 ou 504.
            GeoAPIError: Para qualquer outro status HTTP de erro não específico.
        """
        if response.is_success:
            return

        status_code = response.status_code

        try:
            body = response.json()
            if isinstance(body, dict):
                message = str(body.get("detail", response.text))
            else:
                message = response.text or f"Erro HTTP {status_code}"
        except Exception:  # noqa: BLE001
            body = None
            message = response.text or f"Erro HTTP {status_code}"

        if status_code == 401:
            raise AuthenticationError(
                message, status_code=status_code, response_data=body
            )

        if status_code == 404:
            raise AddressNotFound(message, status_code=status_code, response_data=body)

        if status_code == 429:
            retry_after = _parse_retry_after(response.headers.get("Retry-After"))

            raise RateLimitExceeded(
                message, retry_after=retry_after, response_data=body
            )

        if status_code in (500, 502, 503, 504):
            raise ServerError(message, status_code=status_code, response_data=body)

        raise GeoAPIError(message, status_code=status_code, response_data=body)

    def _compute_retry_wait(self, retry_state: RetryCallState) -> float:
        """Calcula o tempo de espera entre retentativas priorizando ``Retry-After``.

        Args:
            retry_state (RetryCallState): Estado atual da retentativa gerenciado pelo Tenacity.

        Returns:
            float: Intervalo de espera em segundos (limitado a 60.0s).
        """
        outcome = retry_state.outcome
        if outcome is not None:
            exc = outcome.exception()
            if isinstance(exc, RateLimitExceeded) and exc.retry_after is not None:
                return min(60.0, max(0.0, exc.retry_after))

        fallback_wait = wait_exponential_jitter(
            multiplier=self.settings.backoff_factor, max=30.0
        )
        return float(fallback_wait(retry_state))

    async def _request_with_backoff(
        self, method: str, url: str, **kwargs: Any
    ) -> httpx.Response:
        """Executa uma requisição HTTP aplicando Exponential Backoff com jitter e suporte a ``Retry-After``.

        Apenas exceções temporárias (``RateLimitExceeded``, ``ServerError``, ``HTTPConnectionError``)
        são retentadas até o limite estipulado em ``self.settings.max_retries``.

        Args:
            method (str): Método HTTP (``'GET'``, ``'POST'``, etc.).
            url (str): Endpoint relativo ou URL de destino.
            **kwargs (Any): Argumentos adicionais repassados para ``httpx.AsyncClient.request``.

        Returns:
            httpx.Response: Resposta HTTP de sucesso (status 2xx).

        Raises:
            AuthenticationError: Se a API Key for inválida (HTTP 401).
            AddressNotFound: Se o recurso não for encontrado (HTTP 404).
            RateLimitExceeded: Se o limite de retentativas for atingido sob 429.
            ServerError: Se o servidor persistir em erro 5xx após as retentativas.
            HTTPConnectionError: Se a conexão física falhar consecutivamente.
        """
        http_client = self._ensure_http_client()
        retrier = AsyncRetrying(
            stop=stop_after_attempt(self.settings.max_retries),
            wait=self._compute_retry_wait,
            retry=retry_if_exception_type(
                (RateLimitExceeded, ServerError, HTTPConnectionError)
            ),
            reraise=True,
        )

        async for attempt in retrier:
            with attempt:
                try:
                    response = await http_client.request(method, url, **kwargs)
                    self._handle_response_error(response)
                except httpx.RequestError as exc:
                    logger.warning(
                        f"Falha de conexão com a API de Geocodificação: {exc}. "
                        f"Tentativa {attempt.retry_state.attempt_number} de {self.settings.max_retries}"
                    )
                    raise HTTPConnectionError(f"Erro de conexão HTTP: {exc}") from exc
                except (RateLimitExceeded, ServerError) as exc:
                    logger.warning(
                        f"Requisição falhou com status temporário ({exc.status_code}): {exc.message}. "
                        f"Tentativa {attempt.retry_state.attempt_number} de {self.settings.max_retries}"
                    )
                    raise
                else:
                    return response

        raise GeoAPIError("Falha inesperada no fluxo de retentativa.")

    # -------------------------------------------------------------------------
    # Métodos Assíncronos da API Pública
    # -------------------------------------------------------------------------

    async def health_check(self) -> HealthResponse:
        """Consulta o endpoint de saúde e diagnóstico ativo da API de Geocodificação.

        Returns:
            HealthResponse: Objeto contendo o status global ('online', 'degraded', 'offline')
                e os diagnósticos individuais da base PostgreSQL e do servidor Nominatim.

        Raises:
            HTTPConnectionError: Se houver falha física de conexão com o servidor.
            GeoAPIError: Caso a resposta da API não seja um JSON válido de diagnóstico.
        """
        http_client = self._ensure_http_client()
        try:
            response = await http_client.get("/health")
        except httpx.RequestError as exc:
            raise HTTPConnectionError(f"Erro de conexão HTTP: {exc}") from exc

        if response.status_code not in (200, 503):
            self._handle_response_error(response)

        try:
            return HealthResponse.model_validate(response.json())
        except Exception as exc:
            raise GeoAPIError(
                f"Resposta inválida do endpoint /health: {exc}",
                status_code=response.status_code,
            ) from exc

    async def geocode(self, address: str) -> GeocodingResponse:
        """Converte um endereço textual completo em coordenadas geográficas (Latitude e Longitude).

        Args:
            address (str): Endereço residencial ou comercial completo.

        Returns:
            GeocodingResponse: Dados com coordenadas, endereço formatado e origem do resultado ('cache' ou 'nominatim').

        Raises:
            AuthenticationError: Se a API Key fornecida for inválida (HTTP 401).
            AddressNotFound: Se o endereço não for localizado (HTTP 404).
            RateLimitExceeded: Se o limite de taxa for ultrapassado e as retentativas esgotarem (HTTP 429).
            ServerError: Se a API interna ou o Nominatim falharem (HTTP 5xx).

        Example:
            >>> result = await client.geocode("Avenida Anhanguera, Goiânia")
            >>> print(result.data.latitude, result.data.longitude)
        """
        response = await self._request_with_backoff(
            "GET", "/geocoding/search", params={"address": address}
        )

        return GeocodingResponse.model_validate(response.json())

    async def batch_geocode(self, addresses: list[str]) -> BatchGeocodingResponse:
        """Geocodifica múltiplos endereços em lote fracionando automaticamente em sub-lotes de no máximo 100 itens.

        Aplica retentativa automática com Exponential Backoff para garantir que as requisições
        em lote não falhem devido a limitações temporárias de taxa. Erros de autenticação
        (HTTP 401) são propagados imediatamente para evitar falhas silenciosas.

        Args:
            addresses (list[str]): Lista contendo os endereços a serem geocodificados.

        Returns:
            BatchGeocodingResponse: Resposta em lote mantendo a mesma ordem original da lista.

        Raises:
            AuthenticationError: Se a API Key for inválida (HTTP 401).
        """
        if not addresses:
            return BatchGeocodingResponse(results=[])

        batch_size = 100
        all_results = []

        for i in range(0, len(addresses), batch_size):
            chunk = addresses[i : i + batch_size]
            payload = BatchGeocodingRequest(addresses=chunk).model_dump()
            try:
                response = await self._request_with_backoff(
                    "POST", "/geocoding/search/batch", json=payload
                )
                sub_batch = BatchGeocodingResponse.model_validate(response.json())
                all_results.extend(sub_batch.results)
            except AuthenticationError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    f"Falha no sub-lote de geocodificação ({i} a {i + len(chunk)}): {exc}"
                )
                empty_results = [
                    GeocodingResponse(
                        source="error",
                        data=None,
                    )
                    for _ in chunk
                ]
                all_results.extend(empty_results)

        return BatchGeocodingResponse(results=all_results)

    async def reverse_geocode(
        self, latitude: float, longitude: float
    ) -> ReverseGeocodingResponse:
        """Realiza a geocodificação reversa, convertendo Latitude e Longitude em endereço completo.

        Args:
            latitude (float): Latitude da coordenada (-90.0 a 90.0).
            longitude (float): Longitude da coordenada (-180.0 a 180.0).

        Returns:
            ReverseGeocodingResponse: Dados do endereço encontrado e atributos detalhados.

        Raises:
            AuthenticationError: Se a API Key for inválida (HTTP 401).
            AddressNotFound: Se nenhum endereço for localizado para o ponto informado (HTTP 404).
            RateLimitExceeded: Se o limite de requisições for excedido (HTTP 429).
        """
        params = {"lat": latitude, "lon": longitude}
        response = await self._request_with_backoff(
            "GET", "/geocoding/reverse", params=params
        )

        return ReverseGeocodingResponse.model_validate(response.json())

    async def batch_reverse_geocode(
        self, coordinates: list[CoordinateRequest | tuple[float, float]]
    ) -> BatchReverseGeocodingResponse:
        """Realiza a geocodificação reversa em lote fracionando em sub-lotes de no máximo 100 itens.

        Args:
            coordinates (list[CoordinateRequest | tuple[float, float]]): Lista de objetos
                ``CoordinateRequest`` ou tuplas ``(latitude, longitude)``.

        Returns:
            BatchReverseGeocodingResponse: Lista de resultados na ordem exata solicitada.

        Raises:
            AuthenticationError: Se a API Key for inválida (HTTP 401).
        """
        if not coordinates:
            return BatchReverseGeocodingResponse(results=[])

        coord_objects = [
            c
            if isinstance(c, CoordinateRequest)
            else CoordinateRequest(latitude=c[0], longitude=c[1])
            for c in coordinates
        ]

        batch_size = 100
        all_results = []

        for i in range(0, len(coord_objects), batch_size):
            chunk = coord_objects[i : i + batch_size]
            payload = BatchReverseGeocodingRequest(coordinates=chunk).model_dump()
            try:
                response = await self._request_with_backoff(
                    "POST", "/geocoding/reverse/batch", json=payload
                )
                sub_batch = BatchReverseGeocodingResponse.model_validate(
                    response.json()
                )
                all_results.extend(sub_batch.results)
            except AuthenticationError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    f"Falha no sub-lote de geocodificação reversa ({i} a {i + len(chunk)}): {exc}"
                )
                empty_results = [
                    ReverseGeocodingResult(
                        query=coord,
                        source="error",
                        data=None,
                    )
                    for coord in chunk
                ]
                all_results.extend(empty_results)

        return BatchReverseGeocodingResponse(results=all_results)

    # -------------------------------------------------------------------------
    # Métodos Síncronos Facilitadores
    # -------------------------------------------------------------------------

    def _run_sync(self, coro_factory: Any) -> Any:
        """Executa uma corrotina em um event loop isolado fechando a sessão interna ao término.

        Evita ``RuntimeError: Event loop is closed`` em chamadas síncronas consecutivas
        na mesma instância de ``GeocodingClient``.

        Args:
            coro_factory (Any): Callable sem argumentos que retorna a corrotina a executar.

        Returns:
            Any: Resultado retornado pela corrotina executada.
        """

        async def _runner() -> Any:
            try:
                return await coro_factory()
            finally:
                if not self._external_client:
                    await self.close()

        return asyncio.run(_runner())

    def geocode_sync(self, address: str) -> GeocodingResponse:
        """Versão síncrona do método ``geocode``.

        Args:
            address (str): Endereço completo para busca.

        Returns:
            GeocodingResponse: Dados de geocodificação direta.
        """
        return self._run_sync(lambda: self.geocode(address))

    def batch_geocode_sync(self, addresses: list[str]) -> BatchGeocodingResponse:
        """Versão síncrona do método ``batch_geocode``.

        Args:
            addresses (list[str]): Lista de endereços.

        Returns:
            BatchGeocodingResponse: Resultados em lote.
        """
        return self._run_sync(lambda: self.batch_geocode(addresses))

    def reverse_geocode_sync(
        self, latitude: float, longitude: float
    ) -> ReverseGeocodingResponse:
        """Versão síncrona do método ``reverse_geocode``.

        Args:
            latitude (float): Latitude.
            longitude (float): Longitude.

        Returns:
            ReverseGeocodingResponse: Endereço retornado.
        """
        return self._run_sync(lambda: self.reverse_geocode(latitude, longitude))

    def batch_reverse_geocode_sync(
        self, coordinates: list[CoordinateRequest | tuple[float, float]]
    ) -> BatchReverseGeocodingResponse:
        """Versão síncrona do método ``batch_reverse_geocode``.

        Args:
            coordinates (list[CoordinateRequest | tuple[float, float]]): Lista de coordenadas.

        Returns:
            BatchReverseGeocodingResponse: Resultados ordenados.
        """
        return self._run_sync(lambda: self.batch_reverse_geocode(coordinates))
