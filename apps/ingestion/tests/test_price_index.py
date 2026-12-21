"""Suíte de testes unitários para o módulo do índice FipeZAP e resolução de fallback."""

from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

from src.data import price_index
from src.data.price_index import (
    FIPEZAP_GOIANIA_MONTHLY_PCT,
    apply_fipezap_to_dataframe,
    compute_cumulative_factor,
    resolve_fallback_dataset,
    resolve_reference_months,
)


def test_resolve_reference_months_default_and_valid():
    """Valida resolução do mês mais recente por padrão e de listas explícitas válidas."""
    latest = max(FIPEZAP_GOIANIA_MONTHLY_PCT.keys())
    assert resolve_reference_months() == [latest]
    assert resolve_reference_months(["2026-01", "2026-02"]) == ["2026-01", "2026-02"]


def test_resolve_reference_months_unknown_raises():
    """Garante ValueError explícito quando um mês inexistente é solicitado."""
    with pytest.raises(ValueError, match="2099-01"):
        resolve_reference_months(["2026-01", "2099-01"])


def test_compute_cumulative_factor_single_compound_and_custom():
    """Valida cálculo composto de fator para mês único, múltiplos meses e taxas customizadas."""
    expected_single = round(1.0 + FIPEZAP_GOIANIA_MONTHLY_PCT["2026-03"] / 100.0, 6)
    assert compute_cumulative_factor(months=["2026-03"]) == expected_single

    expected_compound = round(
        (1.0 + FIPEZAP_GOIANIA_MONTHLY_PCT["2026-01"] / 100.0)
        * (1.0 + FIPEZAP_GOIANIA_MONTHLY_PCT["2026-02"] / 100.0),
        6,
    )
    assert compute_cumulative_factor(months=["2026-01", "2026-02"]) == expected_compound
    assert compute_cumulative_factor(custom_rates_pct=[1.0, 2.0]) == round(
        1.01 * 1.02, 6
    )


def test_apply_fipezap_to_dataframe_rounds_and_preserves_original():
    """Garante arredondamento em 2 casas, preservação do DataFrame original e timestamp ISO."""
    original = pd.DataFrame({"id": ["1", "2"], "preco": [100000.0, "invalido"]})
    adjusted = apply_fipezap_to_dataframe(original, factor=1.0083)

    assert original["preco"].iloc[0] == 100000.0
    assert "scraped_at" not in original.columns
    assert adjusted["preco"].iloc[0] == 100830.0
    assert pd.isna(adjusted["preco"].iloc[1])
    parsed_ts = datetime.fromisoformat(adjusted["scraped_at"].iloc[0])
    assert parsed_ts.tzinfo is not None

    # DataFrame sem coluna preco não deve falhar
    no_price = pd.DataFrame({"id": ["1"]})
    adjusted_no_price = apply_fipezap_to_dataframe(no_price, factor=1.01)
    assert "scraped_at" in adjusted_no_price.columns


def test_resolve_fallback_dataset_explicit_and_candidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Valida resolução por caminho explícito, rejeição de arquivo vazio e busca nos candidatos."""
    valid_file = tmp_path / "valid.csv"
    valid_file.write_text("id,preco\n1,500000\n", encoding="utf-8")
    empty_file = tmp_path / "empty.csv"
    empty_file.write_text("", encoding="utf-8")

    assert resolve_fallback_dataset(valid_file) == valid_file
    assert resolve_fallback_dataset(empty_file) is None
    assert resolve_fallback_dataset(tmp_path / "missing.csv") is None

    monkeypatch.setattr(
        price_index,
        "DEFAULT_FALLBACK_CANDIDATES",
        (tmp_path / "nope.csv", empty_file, valid_file),
    )
    assert resolve_fallback_dataset() == valid_file

    monkeypatch.setattr(
        price_index,
        "DEFAULT_FALLBACK_CANDIDATES",
        (tmp_path / "nope.csv",),
    )
    assert resolve_fallback_dataset() is None
