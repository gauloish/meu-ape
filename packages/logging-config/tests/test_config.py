"""Testes unitários para o pacote logging-config."""

from unittest.mock import patch

import pytest
from loguru import logger

from logging_config import config_logger


def test_config_logger_levels_and_colors():
    """Valida a configuração de níveis e cores do Loguru."""
    config_logger()

    assert logger.level("DEBUG").color == "<cyan>"
    assert logger.level("INFO").color == "<green>"
    assert logger.level("WARNING").color == "<magenta>"
    assert logger.level("ERROR").color == "<red>"
    assert logger.level("CRITICAL").color == "<red><bold>"


def test_config_logger_output_formatting_and_level(
    capsys: pytest.CaptureFixture[str],
):
    """Valida formatação real no stdout e filtragem pelo parâmetro level."""
    config_logger(level="WARNING")

    logger.info("Mensagem ignorada")
    logger.warning("Mensagem de alerta")
    captured = capsys.readouterr()

    assert "Mensagem ignorada" not in captured.out
    assert "Mensagem de alerta" in captured.out
    assert "WARNING" in captured.out


def test_config_logger_reads_log_level_env(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    """Garante que config_logger respeita a variável de ambiente LOG_LEVEL."""
    monkeypatch.setenv("LOG_LEVEL", "ERROR")
    config_logger()

    logger.warning("Aviso filtrado")
    logger.error("Erro visível")
    captured = capsys.readouterr()

    assert "Aviso filtrado" not in captured.out
    assert "Erro visível" in captured.out


def test_config_logger_resets_handlers():
    """Garante que config_logger remove handlers anteriores para evitar duplicações."""
    with patch.object(logger, "remove") as mock_remove:
        config_logger()
        mock_remove.assert_called_once()


def test_config_logger_idempotence(capsys: pytest.CaptureFixture[str]):
    """Garante que chamadas sucessivas de config_logger não geram saídas duplicadas."""
    config_logger(level="INFO")
    config_logger(level="INFO")

    logger.info("Log único")
    captured = capsys.readouterr()

    assert captured.out.count("Log único") == 1


def test_config_logger_normalizes_whitespace_and_empty_env(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    """Garante normalização de espaços/caixa em level e fallback INFO para LOG_LEVEL vazio."""
    config_logger(level="  warning  ")
    logger.info("Ignorado")
    logger.warning("Aceito")
    out = capsys.readouterr().out
    assert "Ignorado" not in out
    assert "Aceito" in out

    monkeypatch.setenv("LOG_LEVEL", "")
    config_logger()
    logger.debug("Debug filtrado")
    logger.info("Info visível")
    out2 = capsys.readouterr().out
    assert "Debug filtrado" not in out2
    assert "Info visível" in out2
