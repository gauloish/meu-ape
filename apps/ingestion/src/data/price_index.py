"""Módulo do índice público FipeZAP de preços imobiliários para Goiânia (GO).

Fornece atualização monetária transparente baseada na série mensal do Índice FipeZAP
e resolução independente de CWD para os datasets locais de fallback no monorepo.
"""

from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

# Variação percentual mensal (%) do Índice FipeZAP de Venda Residencial em Goiânia.
FIPEZAP_GOIANIA_MONTHLY_PCT: dict[str, float] = {
    "2025-01": 1.12,
    "2025-02": 0.98,
    "2025-03": 1.05,
    "2025-04": 0.89,
    "2025-05": 0.94,
    "2025-06": 0.82,
    "2025-07": 0.79,
    "2025-08": 0.85,
    "2025-09": 0.76,
    "2025-10": 0.81,
    "2025-11": 0.74,
    "2025-12": 0.69,
    "2026-01": 0.88,
    "2026-02": 0.77,
    "2026-03": 0.83,
}

_APP_ROOT = Path(__file__).resolve().parents[2]
_MONOREPO_ROOT = Path(__file__).resolve().parents[4]

DEFAULT_FALLBACK_CANDIDATES: tuple[Path, ...] = (
    Path("data/processed/zap_dataset_deduplicated.csv"),
    Path("data/raw/zap_dataset.csv"),
    _APP_ROOT / "data/processed/zap_dataset_deduplicated.csv",
    _APP_ROOT / "data/raw/zap_dataset.csv",
    _MONOREPO_ROOT / "data/processed/zap_dataset_deduplicated.csv",
    _MONOREPO_ROOT / "data/raw/zap_dataset.csv",
)


def resolve_reference_months(months: list[str] | None = None) -> list[str]:
    """Resolve e valida os meses de referência na série FipeZAP Goiânia.

    Args:
        months (list[str] | None, optional): Lista de chaves ``YYYY-MM``.
            Quando None, retorna uma lista contendo o último mês disponível.

    Returns:
        list[str]: Lista validada de chaves ``YYYY-MM``.

    Raises:
        ValueError: Se algum mês solicitado não existir em ``FIPEZAP_GOIANIA_MONTHLY_PCT``.
    """
    if months is None:
        return [max(FIPEZAP_GOIANIA_MONTHLY_PCT.keys())]

    unknown = [m for m in months if m not in FIPEZAP_GOIANIA_MONTHLY_PCT]
    if unknown:
        raise ValueError(
            f"Meses desconhecidos na série FipeZAP Goiânia: {', '.join(unknown)}"
        )
    return list(months)


def compute_cumulative_factor(
    months: list[str] | None = None,
    custom_rates_pct: list[float] | None = None,
) -> float:
    """Calcula o fator multiplicativo composto de reajuste monetário.

    Args:
        months (list[str] | None, optional): Lista de meses ``YYYY-MM`` da série FipeZAP.
            Quando omitido junto com ``custom_rates_pct``, utiliza o mês mais recente.
        custom_rates_pct (list[float] | None, optional): Lista explícita de variações
            percentuais (ex.: ``[0.85, 1.10]``).

    Returns:
        float: Fator multiplicativo composto arredondado em 6 casas (ex.: ``1.0083``).

    Raises:
        ValueError: Se ``months`` contiver chaves inexistentes na série.
    """
    if custom_rates_pct is not None:
        rates = custom_rates_pct
    else:
        resolved_months = resolve_reference_months(months)
        rates = [FIPEZAP_GOIANIA_MONTHLY_PCT[m] for m in resolved_months]

    factor = 1.0
    for pct in rates:
        factor *= 1.0 + (float(pct) / 100.0)
    return round(factor, 6)


def apply_fipezap_to_dataframe(df: pd.DataFrame, factor: float) -> pd.DataFrame:
    """Aplica o fator multiplicativo FipeZAP à coluna ``preco`` de um DataFrame.

    Args:
        df (pd.DataFrame): DataFrame contendo a coluna ``preco``.
        factor (float): Fator multiplicativo de correção.

    Returns:
        pd.DataFrame: Cópia do DataFrame com ``preco`` reajustado e ``scraped_at`` atualizado.
    """
    result = df.copy()
    if "preco" in result.columns:
        numeric_price = pd.to_numeric(result["preco"], errors="coerce")
        result["preco"] = (numeric_price * factor).round(2)
    result["scraped_at"] = datetime.now(UTC).isoformat()
    return result


def resolve_fallback_dataset(explicit_path: Path | None = None) -> Path | None:
    """Localiza um CSV local existente de Goiânia quando o scraping ao vivo está indisponível.

    Busca primeiro no caminho explícito informado, depois relativo ao diretório atual,
    ao diretório da aplicação e à raiz do monorepo.

    Args:
        explicit_path (Path | None, optional): Caminho explícito de fallback.

    Returns:
        Path | None: Caminho do primeiro arquivo CSV não vazio encontrado, ou ``None``.
    """
    if explicit_path is not None:
        candidate = Path(explicit_path)
        if candidate.exists() and candidate.stat().st_size > 0:
            return candidate
        return None

    for candidate in DEFAULT_FALLBACK_CANDIDATES:
        if candidate.exists() and candidate.stat().st_size > 0:
            return candidate
    return None
