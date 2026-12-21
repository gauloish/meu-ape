"""Suíte de testes unitários para o validador de cobertura do dataset local (validator.py)."""

from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from src.data import validator


def _resp(status_code: int, text: str = "") -> SimpleNamespace:
    return SimpleNamespace(status_code=status_code, text=text)


class FakeSession:
    """Sessão HTTP falsa que registra URLs consultadas e controle de fechamento."""

    def __init__(self, responses: list[SimpleNamespace | Exception]) -> None:
        self.responses = list(responses)
        self.urls: list[str] = []
        self.closed = False

    def get(self, url: str, **_kwargs):
        self.urls.append(url)
        item = self.responses.pop(0) if self.responses else _resp(200, "<h1>0</h1>")
        if isinstance(item, Exception):
            raise item
        return item

    def close(self) -> None:
        self.closed = True


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    """Elimina esperas de rate limit para manter os testes instantâneos."""
    monkeypatch.setattr(validator.time, "sleep", lambda *_args: None)


def test_fetch_count_parses_formatted_h1_total():
    """Valida a extração de totais com separador de milhar a partir da tag <h1>."""
    session = FakeSession(
        [
            _resp(
                200,
                "<html><body><h1>9.267 imóveis à venda em Goiânia</h1></body></html>",
            )
        ]
    )
    assert validator._fetch_count(session, "https://example.test/venda") == 9267


def test_fetch_count_retries_on_429_then_succeeds():
    """Valida retentativa após HTTP 429 até obter resposta HTTP 200."""
    session = FakeSession(
        [
            _resp(429, "Too Many Requests"),
            _resp(200, "<html><h1>1.450 casas</h1></html>"),
        ]
    )
    assert validator._fetch_count(session, "https://example.test/casas") == 1450
    assert len(session.urls) == 2


def test_fetch_count_returns_zero_when_h1_missing_or_errors():
    """Valida retorno 0 quando não há <h1> ou quando todas as tentativas falham."""
    session_no_h1 = FakeSession([_resp(200, "<html><p>sem titulo</p></html>")])
    assert validator._fetch_count(session_no_h1, "https://example.test/vazio") == 0

    session_err = FakeSession([ConnectionError("offline")] * 3)
    assert validator._fetch_count(session_err, "https://example.test/erro") == 0
    assert len(session_err.urls) == 3


def test_validate_coverage_reads_csv_and_closes_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Valida leitura do CSV com coluna id, consulta de categorias e fechamento garantido da sessão."""
    csv_path = tmp_path / "zap.csv"
    pd.DataFrame(
        [
            {"id": "1", "url": "https://www.zapimoveis.com.br/imovel/apartamento-1/"},
            {"id": "2", "url": "https://www.zapimoveis.com.br/imovel/casa-2/"},
            {"id": "1", "url": "https://www.zapimoveis.com.br/imovel/apartamento-1/"},
        ]
    ).to_csv(csv_path, index=False)

    monkeypatch.setattr(
        validator,
        "CATEGORIES",
        [("Apartamentos", "apartamentos"), ("Casas", "casas")],
    )
    session = FakeSession(
        [
            _resp(200, "<h1>500 apartamentos</h1>"),
            _resp(200, "<h1>300 casas</h1>"),
            _resp(200, "<h1>800 imóveis</h1>"),
        ]
    )
    monkeypatch.setattr(validator, "_build_session", lambda: session)

    validator.validate_coverage(dataset_path=csv_path)

    assert len(session.urls) == 3
    assert session.closed is True


def test_validate_coverage_supports_listing_id_and_missing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Valida suporte à coluna listing_id e retorno silencioso quando o arquivo não existe."""
    built = False

    def _fail_if_called():
        nonlocal built
        built = True
        return FakeSession([])

    monkeypatch.setattr(validator, "_build_session", _fail_if_called)
    validator.validate_coverage(dataset_path=tmp_path / "inexistente.csv")
    assert built is False

    csv_path = tmp_path / "listing_id.csv"
    pd.DataFrame([{"listing_id": "10"}, {"listing_id": "20"}]).to_csv(
        csv_path, index=False
    )
    monkeypatch.setattr(validator, "CATEGORIES", [("Casas", "casas")])
    session = FakeSession([_resp(200, "<h1>100</h1>"), _resp(200, "<h1>200</h1>")])
    monkeypatch.setattr(validator, "_build_session", lambda: session)

    validator.validate_coverage(dataset_path=csv_path)

    assert session.closed is True
    assert len(session.urls) == 2
