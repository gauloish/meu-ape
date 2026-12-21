"""Suíte de testes unitários para os pipelines de coleta diária, fallback local e carga em lote."""

from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy.orm import Session, sessionmaker

from src.database import Listing, ListingRepository
from src.pipeline import daily_scrape, load_csv
from tests.conftest import make_record


@pytest.fixture
def patched_db(
    monkeypatch: pytest.MonkeyPatch, db_engine, session_factory: sessionmaker[Session]
):
    """Aponta os pipelines para o banco SQLite em memória."""
    for module in (daily_scrape, load_csv):
        monkeypatch.setattr(module, "engine", db_engine)
        monkeypatch.setattr(module, "Session", session_factory)
    return session_factory


def _fake_scraper(records: list[dict], calls: list[dict]):
    """Cria um substituto de scrape_full_async que grava os registros fornecidos em data/raw."""

    async def _scrape(**kwargs) -> Path:
        calls.append(kwargs)
        path = Path("data/raw") / kwargs["output_filename"]
        path.parent.mkdir(parents=True, exist_ok=True)
        if records:
            pd.DataFrame(records).to_csv(path, index=False)
        return path

    return _scrape


def test_daily_pipeline_persists_new_listings(workdir: Path, patched_db, monkeypatch):
    """Valida o fluxo completo: IDs conhecidos, coleta, deduplicação física e persistência."""
    with patched_db() as session:
        ListingRepository(session).add_many([make_record("antigo", rua="Rua 1")])

    calls: list[dict] = []
    records = [
        make_record("1"),
        make_record("2", fotos_urls="a"),  # mesmo imóvel físico que "1", menos completo
        make_record("3", rua="Avenida 85", preco=900000.0),
    ]
    monkeypatch.setattr(
        daily_scrape, "scrape_full_async", _fake_scraper(records, calls)
    )

    daily_scrape.run_daily_pipeline(concurrency=2, max_pages=5)

    assert calls[0]["known_ids"] == {"antigo"}
    assert calls[0]["concurrency"] == 2
    assert calls[0]["max_pages"] == 5
    with patched_db() as session:
        assert ListingRepository(session).get_all_ids() == {"antigo", "1", "3"}
    assert list((workdir / "data" / "processed").glob("zap_daily_*_dedup.csv"))


def test_daily_pipeline_dry_run_does_not_write(workdir: Path, patched_db, monkeypatch):
    """Valida que o modo dry-run não grava no banco."""
    monkeypatch.setattr(
        daily_scrape, "scrape_full_async", _fake_scraper([make_record("1")], [])
    )

    daily_scrape.run_daily_pipeline(dry_run=True)

    with patched_db() as session:
        assert ListingRepository(session).get_all_ids() == set()


def test_daily_pipeline_exits_when_nothing_scraped(
    workdir: Path, patched_db, monkeypatch
):
    """Valida a saída antecipada quando a coleta não produz arquivo e não há fallback."""
    monkeypatch.setattr(daily_scrape, "scrape_full_async", _fake_scraper([], []))
    monkeypatch.setattr(daily_scrape, "resolve_fallback_dataset", lambda _p=None: None)

    daily_scrape.run_daily_pipeline()

    assert not (workdir / "data" / "processed").exists()


def test_daily_pipeline_uses_local_fallback_and_fipezap_when_blocked(
    workdir: Path, patched_db, monkeypatch
):
    """Valida que o pipeline usa o CSV local e aplica FipeZAP quando a coleta ao vivo é bloqueada."""
    monkeypatch.setattr(daily_scrape, "scrape_full_async", _fake_scraper([], []))

    fallback = workdir / "goiania_base.csv"
    pd.DataFrame([make_record("2900855395", preco=1000000.0)]).to_csv(
        fallback, index=False
    )

    daily_scrape.run_daily_pipeline(fallback_csv=fallback, apply_fipezap=True)

    with patched_db() as session:
        repo = ListingRepository(session)
        assert repo.get_all_ids() == {"2900855395"}
        listing = session.get(Listing, "2900855395")
        assert listing is not None
        assert listing.preco is not None
        assert listing.preco > 1000000.0
        history = repo.get_price_history("2900855395")
        assert len(history) == 1
        assert history[0].fonte == "fipezap_index"


def test_run_fipezap_update_adjusts_stored_listings(patched_db):
    """Valida a atualização direta pelo índice FipeZAP e idempotência por mês de referência."""
    with patched_db() as session:
        ListingRepository(session).add_many([make_record("1", preco=500000.0)])

    updated = daily_scrape.run_fipezap_update(custom_rate_pct=1.0)
    assert updated == 1

    with patched_db() as session:
        repo = ListingRepository(session)
        history = repo.get_price_history("1")
        assert [h.preco for h in history] == [500000.0, 505000.0]

    # Aplicação mensal idempotente: segunda chamada para o mesmo mês não reaplica o reajuste
    first_month_update = daily_scrape.run_fipezap_update(months=["2026-03"])
    second_month_update = daily_scrape.run_fipezap_update(months=["2026-03"])
    assert first_month_update == 1
    assert second_month_update == 0


def test_run_fipezap_update_unknown_month_raises(patched_db):
    """Garante erro explícito quando um mês inexistente na série FipeZAP é solicitado."""
    with pytest.raises(ValueError, match="Meses desconhecidos"):
        daily_scrape.run_fipezap_update(months=["2099-12"])


def test_load_csv_inserts_in_chunks(tmp_path: Path, patched_db):
    """Valida a carga em lote de um CSV existente, ignorando IDs repetidos."""
    csv_path = tmp_path / "dataset.csv"
    ids = ["2902564623", "2835720338", "2857048455", "2771234567", "2700000001"]
    pd.DataFrame([make_record(i) for i in ids] + [make_record(ids[0])]).to_csv(
        csv_path, index=False
    )

    load_csv.load_csv_to_db(csv_path, chunk_size=2)

    with patched_db() as session:
        assert ListingRepository(session).get_all_ids() == set(ids)


def test_load_csv_missing_file(tmp_path: Path, patched_db):
    """Valida que um arquivo inexistente não gera exceção."""
    load_csv.load_csv_to_db(tmp_path / "inexistente.csv")


def test_daily_pipeline_fallback_does_not_regress_existing_db_prices(
    workdir: Path, patched_db, monkeypatch
):
    """Regressão: fallback estático não deve sobrescrever preços já corrigidos no banco."""
    with patched_db() as session:
        ListingRepository(session).add_many(
            [make_record("2900855395", preco=1050000.0)], source="fipezap_index"
        )

    monkeypatch.setattr(daily_scrape, "scrape_full_async", _fake_scraper([], []))
    fallback = workdir / "goiania_static.csv"
    pd.DataFrame(
        [
            make_record("2900855395", preco=1000000.0),
            make_record("2900855396", preco=700000.0, rua="Rua Nova"),
        ]
    ).to_csv(fallback, index=False)

    daily_scrape.run_daily_pipeline(fallback_csv=fallback, apply_fipezap=True)

    with patched_db() as session:
        existing = session.get(Listing, "2900855395")
        added = session.get(Listing, "2900855396")
        assert existing is not None
        assert existing.preco == 1050000.0
        assert added is not None
        assert added.preco == 700000.0
        history = ListingRepository(session).get_price_history("2900855395")
        assert len(history) == 1


def test_pipelines_publish_hf_snapshot_when_flag_enabled(
    workdir: Path, patched_db, monkeypatch
):
    """Garante que publish_hf=True invoca publish_snapshot_to_hub em ambos os pipelines."""
    published: list[str | None] = []
    monkeypatch.setattr(
        daily_scrape,
        "publish_snapshot_to_hub",
        lambda repo_id=None: published.append(repo_id),
    )
    monkeypatch.setattr(
        daily_scrape, "scrape_full_async", _fake_scraper([make_record("1")], [])
    )

    daily_scrape.run_daily_pipeline(publish_hf=True, hf_repo_id="org/goiania-ds")
    daily_scrape.run_fipezap_update(
        custom_rate_pct=0.5, publish_hf=True, hf_repo_id="org/goiania-ds"
    )

    assert published == ["org/goiania-ds", "org/goiania-ds"]
