"""Abstração de clientes HTTP síncrono e assíncrono para o pipeline de ingestão.

Fornece clientes com cabeçalhos padrão, backoff exponencial em HTTP 429 e
diagnóstico de bloqueios HTTP 403/429 sem evasão anti-bot ou falsificação de TLS.
"""

import asyncio
import contextlib
import contextvars
import logging
import random
import threading
import time
from typing import Any, Self

try:
    from curl_cffi import requests as cffi_requests
    from curl_cffi.requests import AsyncSession

    HAS_CURL_CFFI = True
except ImportError:
    cffi_requests = None  # type: ignore[assignment]
    AsyncSession = None  # type: ignore[assignment, misc]
    HAS_CURL_CFFI = False

import requests as stdlib_requests

from src.scraping.config import BASE_URL, DEFAULT_HEADERS

logger = logging.getLogger(__name__)


class SyncHttpClient:
    """Cliente HTTP síncrono thread-safe com retentativas e diagnóstico de bloqueio.

    Mantém uma sessão isolada por thread via ``threading.local`` e protege os
    contadores compartilhados com ``threading.Lock``.
    """

    MAX_RETRIES = 3

    def __init__(self) -> None:
        """Inicializa o cliente HTTP síncrono com armazenamento por thread."""
        self.blocked_count: int = 0
        self.rate_limited_count: int = 0
        self._stats_lock = threading.Lock()
        self._thread_local = threading.local()
        self._thread_local.last_status_code = None
        self._thread_local.session = self._build_session()

    @property
    def last_status_code(self) -> int | None:
        """Retorna o último código HTTP observado na thread atual."""
        return getattr(self._thread_local, "last_status_code", None)

    @last_status_code.setter
    def last_status_code(self, value: int | None) -> None:
        self._thread_local.last_status_code = value

    @property
    def _session(self) -> Any:
        """Retorna a sessão HTTP pertencente à thread atual, criando-a sob demanda."""
        session = getattr(self._thread_local, "session", None)
        if session is None:
            session = self._build_session()
            self._thread_local.session = session
        return session

    @_session.setter
    def _session(self, value: Any) -> None:
        self._thread_local.session = value

    @property
    def is_blocked(self) -> bool:
        """Retorna True se a última resposta HTTP da thread atual foi bloqueio (403 ou 429)."""
        return self.last_status_code in (403, 429)

    def get(self, url: str) -> str:
        """Obtém o conteúdo HTML de uma URL com retentativas e backoff.

        Args:
            url (str): URL alvo da consulta.

        Returns:
            str: Corpo HTML retornado em HTTP 200 ou string vazia em caso de falha.
        """
        for attempt in range(1, self.MAX_RETRIES + 1):
            if attempt > 1:
                self._session = self._build_session()

            try:
                resp = self._session.get(url, timeout=12)

                self.last_status_code = resp.status_code

                if resp.status_code == 200:
                    return resp.text
                if resp.status_code in (404, 410):
                    return ""
                if resp.status_code == 429:
                    with self._stats_lock:
                        self.rate_limited_count += 1
                    wait = min(
                        45.0, 8.0 * (1.5 ** (attempt - 1)) + random.uniform(1.0, 3.0)
                    )
                    logger.warning(
                        "[HTTP Transport Block] HTTP 429 Rate Limit for %s - waiting %.1fs (attempt %d/%d).",
                        url,
                        wait,
                        attempt,
                        self.MAX_RETRIES,
                    )
                    if attempt < self.MAX_RETRIES:
                        time.sleep(wait)
                    continue

                if resp.status_code == 403:
                    with self._stats_lock:
                        self.blocked_count += 1
                    logger.warning(
                        "[HTTP Transport Block] HTTP 403 Forbidden (WAF/Edge) for %s (attempt %d/%d).",
                        url,
                        attempt,
                        self.MAX_RETRIES,
                    )
                    if attempt < self.MAX_RETRIES:
                        time.sleep(random.uniform(2.0, 4.0))
                    continue

                logger.warning(
                    "HTTP status %d for %s (attempt %d/%d).",
                    resp.status_code,
                    url,
                    attempt,
                    self.MAX_RETRIES,
                )
                if attempt < self.MAX_RETRIES:
                    time.sleep(2.0)
                else:
                    return ""

            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Connection error for %s (attempt %d/%d): %s",
                    url,
                    attempt,
                    self.MAX_RETRIES,
                    exc,
                )
                if attempt < self.MAX_RETRIES:
                    time.sleep(2.0)
                else:
                    return ""

        return ""

    def _build_session(self) -> Any:
        """Constrói uma sessão HTTP padrão sem falsificação de fingerprint."""
        if HAS_CURL_CFFI and cffi_requests is not None:
            return cffi_requests.Session(headers=DEFAULT_HEADERS)
        session = stdlib_requests.Session()
        session.headers.update(DEFAULT_HEADERS)
        return session


class AsyncHttpClient:
    """Cliente HTTP assíncrono com controle de concorrência por semáforo.

    Registra estatísticas de bloqueio HTTP 403/429 sem técnicas de evasão anti-bot.
    """

    MAX_RETRIES = 3

    def __init__(self, semaphore: asyncio.Semaphore) -> None:
        """Inicializa o cliente HTTP assíncrono.

        Args:
            semaphore (asyncio.Semaphore): Limitador de conexões HTTP simultâneas.
        """
        self.semaphore = semaphore
        self._session: Any = None
        self._lock = asyncio.Lock()
        self._warmed = False
        self._last_status_var: contextvars.ContextVar[int | None] = (
            contextvars.ContextVar(f"async_http_last_status_{id(self)}", default=None)
        )
        self.blocked_count: int = 0
        self.rate_limited_count: int = 0

    @property
    def last_status_code(self) -> int | None:
        """Retorna o último código HTTP observado na tarefa assíncrona atual."""
        return self._last_status_var.get()

    @last_status_code.setter
    def last_status_code(self, value: int | None) -> None:
        self._last_status_var.set(value)

    @property
    def is_blocked(self) -> bool:
        """Retorna True se a última resposta HTTP da tarefa atual foi bloqueio (403 ou 429)."""
        return self.last_status_code in (403, 429)

    async def __aenter__(self) -> Self:
        """Entra no contexto assíncrono instanciando e validando a ``AsyncSession``."""
        if AsyncSession is None:
            raise RuntimeError(
                "Dependência 'curl-cffi' não instalada para execução assíncrona."
            )
        self._session = AsyncSession(headers=DEFAULT_HEADERS)
        await self._warmup_session()
        return self

    async def __aexit__(self, *_: object) -> None:
        """Encerra o contexto assíncrono fechando a ``AsyncSession`` ativa."""
        if self._session:
            with contextlib.suppress(Exception):
                await self._session.close()

    async def _warmup_session(self) -> None:
        """Executa verificação inicial de conectividade contra ``BASE_URL``."""
        session = self._session
        if not session:
            return
        try:
            resp = await session.get(BASE_URL, headers=DEFAULT_HEADERS, timeout=15)
            if self.last_status_code not in (403, 429):
                self.last_status_code = resp.status_code
            if resp.status_code == 200:
                self._warmed = True
                logger.debug(
                    "Session connectivity verified with %d cookies.",
                    len(session.cookies),
                )
            elif resp.status_code in (403, 429):
                self.blocked_count += int(resp.status_code == 403)
                self.rate_limited_count += int(resp.status_code == 429)
                logger.warning(
                    "[HTTP Transport Block] Initial request to %s blocked with HTTP %d.",
                    BASE_URL,
                    resp.status_code,
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Session connectivity check failed: %s", exc)

    async def _reset_session(self) -> None:
        """Substitui a sessão ativa por uma nova ``AsyncSession`` de forma serializada."""
        if AsyncSession is None:
            return
        async with self._lock:
            old_session = self._session
            self._session = AsyncSession(headers=DEFAULT_HEADERS)
            if old_session:
                with contextlib.suppress(Exception):
                    await old_session.close()
            await self._warmup_session()

    async def get(self, url: str, label: str = "") -> str:
        """Obtém conteúdo HTML de forma assíncrona com controle de concorrência e backoff.

        Args:
            url (str): URL alvo da requisição.
            label (str, optional): Rótulo contextual da partição para logs. Padrão é ``""``.

        Returns:
            str: Corpo HTML em caso de HTTP 200, ou string vazia em falha/bloqueio.
        """
        async with self.semaphore:
            await asyncio.sleep(random.uniform(1.2, 2.8))

            for attempt in range(1, self.MAX_RETRIES + 1):
                try:
                    session = self._session
                    assert session is not None, (
                        "AsyncHttpClient must be used as async context manager"
                    )
                    resp = await session.get(url, headers=DEFAULT_HEADERS, timeout=15)
                    self.last_status_code = resp.status_code

                    if resp.status_code == 200:
                        return resp.text
                    if resp.status_code in (404, 410):
                        return ""
                    if resp.status_code == 429:
                        self.rate_limited_count += 1
                        wait = min(
                            30.0,
                            5.0 * (1.5 ** (attempt - 1)) + random.uniform(1.0, 2.0),
                        )
                        logger.warning(
                            "[%s] [HTTP Transport Block] HTTP 429 Rate Limit (attempt #%d/%d). Waiting %.1fs.",
                            label,
                            attempt,
                            self.MAX_RETRIES,
                            wait,
                        )
                        if attempt < self.MAX_RETRIES:
                            await asyncio.sleep(wait)
                        continue
                    if resp.status_code == 403:
                        self.blocked_count += 1
                        logger.warning(
                            "[%s] [HTTP Transport Block] HTTP 403 Forbidden (attempt #%d/%d). Resetting session.",
                            label,
                            attempt,
                            self.MAX_RETRIES,
                        )
                        if attempt < self.MAX_RETRIES:
                            await self._reset_session()
                            await asyncio.sleep(random.uniform(2.5, 4.0))
                        continue

                    logger.warning(
                        "[%s] HTTP status %d for %s (attempt #%d/%d).",
                        label,
                        resp.status_code,
                        url,
                        attempt,
                        self.MAX_RETRIES,
                    )
                    if attempt < self.MAX_RETRIES:
                        await asyncio.sleep(1.5)
                    else:
                        return ""

                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "[%s] Connection error (attempt #%d/%d): %s",
                        label,
                        attempt,
                        self.MAX_RETRIES,
                        str(exc)[:60],
                    )
                    if attempt < self.MAX_RETRIES:
                        await self._reset_session()
                        await asyncio.sleep(1.5)
                    else:
                        return ""

            return ""
