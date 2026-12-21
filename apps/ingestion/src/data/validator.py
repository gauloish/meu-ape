"""Módulo de validação de cobertura do dataset local em comparação aos totais do portal."""

import re
import time
from pathlib import Path

import pandas as pd
import requests
from bs4 import BeautifulSoup
from loguru import logger

from src.scraping.config import BASE_URL, DEFAULT_CITY_SLUG, DEFAULT_HEADERS

try:
    from curl_cffi import requests as cffi_requests

    HAS_CURL_CFFI = True
except ImportError:
    HAS_CURL_CFFI = False

DATASET_PATH = Path("data/raw/zap_dataset.csv")
CITY_SLUG = DEFAULT_CITY_SLUG
HEADERS = DEFAULT_HEADERS

CATEGORIES: list[tuple[str, str]] = [
    ("Apartamentos", "apartamentos"),
    ("Casas", "casas"),
    ("Casas de Condomínio", "casas-de-condominio"),
    ("Coberturas", "cobertura"),
    ("Flats", "flat"),
    ("Sobrados", "sobrado"),
    ("Lofts", "loft"),
    ("Kitnets", "kitnet"),
    ("Lotes / Terrenos", "lotes-terrenos"),
    ("Comerciais", "imoveis-comerciais"),
]


def _build_session():
    """Cria uma sessão HTTP padrão com os cabeçalhos institucionais configurados."""
    if HAS_CURL_CFFI:
        return cffi_requests.Session(headers=HEADERS)
    session = requests.Session()
    session.headers.update(HEADERS)
    return session


def _fetch_count(session, url: str) -> int:
    """Consulta o total oficial exibido na tag ``<h1>`` de uma categoria do portal.

    Args:
        session: Sessão HTTP ativa.
        url (str): URL da categoria consultada.

    Returns:
        int: Quantidade de anúncios reportada pelo portal ou 0 em caso de falha.
    """
    for attempt in range(3):
        try:
            resp = session.get(url, headers=HEADERS, timeout=10)
            if resp.status_code == 200:
                h1 = BeautifulSoup(resp.text, "html.parser").find("h1")
                if h1:
                    match = re.search(r"([\d\.]+)", h1.text)
                    if match:
                        return int(match.group(1).replace(".", ""))
                return 0
            if resp.status_code == 429:
                time.sleep(3 * (attempt + 1))
        except Exception:  # noqa: BLE001
            time.sleep(2)
    return 0


def validate_coverage(dataset_path: Path = DATASET_PATH) -> None:
    """Compara os totais oficiais do portal com os anúncios únicos do dataset local.

    Args:
        dataset_path (Path, optional): Caminho do arquivo CSV bruto local.
            Padrão é ``data/raw/zap_dataset.csv``.
    """
    if not dataset_path.exists():
        logger.error(f"Arquivo de dataset não encontrado: {dataset_path}")
        return

    df = pd.read_csv(dataset_path, low_memory=False)
    id_col = "id" if "id" in df.columns else "listing_id"
    scraped_total = int(df[id_col].nunique()) if id_col in df.columns else len(df)

    session = _build_session()
    try:
        logger.info("Validação de cobertura do dataset Zap Imóveis — Goiânia")
        logger.info(f"Anúncios únicos locais: {scraped_total}")

        for label, slug in CATEGORIES:
            url = f"{BASE_URL}/venda/{slug}/{CITY_SLUG}/"
            count = _fetch_count(session, url)
            local_count = (
                int(
                    df["url"]
                    .fillna("")
                    .astype(str)
                    .str.contains(slug.rstrip("s"), case=False, regex=False)
                    .sum()
                )
                if "url" in df.columns
                else 0
            )
            logger.info(
                f"{label:<25} | Oficial: {count:>10,} | Local estimado: {local_count:>8,}"
            )
            time.sleep(2)

        total_zap = _fetch_count(session, f"{BASE_URL}/venda/imoveis/{CITY_SLUG}/")

        logger.info(f"Total oficial (Zap): {total_zap:,}")
        logger.info(f"Total único local:   {scraped_total:,}")

        if total_zap > 0:
            pct = (scraped_total / total_zap) * 100
            logger.info(f"Taxa bruta de cobertura: {pct:.1f}%")
    finally:
        if hasattr(session, "close"):
            session.close()


if __name__ == "__main__":
    validate_coverage()
