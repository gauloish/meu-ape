"""Configuração padronizada do logger Loguru para as aplicações do monorepo."""

import os
import sys

from loguru import logger


def config_logger(level: str | None = None) -> None:
    """Configura o logger global com formatação colorida e nível dinâmico.

    Deve ser invocada apenas no ponto de entrada da aplicação hospedeira (nunca
    em tempo de importação de bibliotecas compartilhadas), pois remove sinks
    existentes antes de registrar o sink padronizado em ``sys.stdout``.

    Args:
        level (str | None, optional): Nível mínimo de log (ex.: ``"DEBUG"``, ``"INFO"``,
            ``"WARNING"``, ``"ERROR"``). Quando omitido, lê a variável de ambiente
            ``LOG_LEVEL`` com padrão ``"INFO"``.
    """
    resolved_level = (level or os.getenv("LOG_LEVEL") or "INFO").strip().upper()

    logger.remove()

    logger.level(name="DEBUG", color="<cyan>")
    logger.level(name="INFO", color="<green>")
    logger.level(name="WARNING", color="<magenta>")
    logger.level(name="ERROR", color="<red>")
    logger.level(name="CRITICAL", color="<red><bold>")

    log_format = (
        "[ <bold>{name}:{function}</bold> ] "
        "[ <blue>{time:YYYY-MM-DD HH:mm:ss}</blue> ] "
        "[ <level>{level}</level> ] "
        "{message}"
    )

    logger.add(
        sink=sys.stdout,
        format=log_format,
        level=resolved_level,
    )
