"""Orquestrador diário de coleta, fallback local, deduplicação, FipeZAP e snapshot HF Hub.

Etapas:
1. Pré-carrega IDs existentes no banco de dados para parada antecipada.
2. Executa o scraper assíncrono (ou recorre ao fallback local em caso de bloqueio).
3. Deduplica o CSV bruto por ID, URL canônica e assinatura física do imóvel.
4. Sincroniza anúncios e histórico de preços no PostgreSQL via SQLAlchemy ORM.
5. Opcionalmente publica o snapshot atualizado do banco no Hugging Face Dataset Hub.
"""

import argparse
import asyncio
import logging
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from src.data.deduplicator import deduplicate_dataset
from src.data.price_index import (
    apply_fipezap_to_dataframe,
    compute_cumulative_factor,
    resolve_fallback_dataset,
    resolve_reference_months,
)
from src.database import Base, ListingRepository, Session, engine
from src.pipeline.publish_snapshot import publish_snapshot_to_hub
from src.scraping.zap_scraper_async import scrape_full_async

logger = logging.getLogger(__name__)


def run_fipezap_update(
    months: list[str] | None = None,
    custom_rate_pct: float | None = None,
    dry_run: bool = False,
    publish_hf: bool = False,
    hf_repo_id: str | None = None,
) -> int:
    """Aplica o índice público FipeZAP Goiânia aos imóveis no banco de forma idempotente.

    Args:
        months (list[str] | None, optional): Lista de meses ``YYYY-MM`` da série FipeZAP.
        custom_rate_pct (float | None, optional): Variação percentual explícita (ex.: ``0.83``).
        dry_run (bool, optional): Se True, calcula o fator sem alterar o banco. Padrão é False.
        publish_hf (bool, optional): Se True, publica snapshot atualizado no HF Hub após o ajuste.
            Padrão é False.
        hf_repo_id (str | None, optional): ID do repositório de dataset no HF Hub.

    Returns:
        int: Quantidade de imóveis atualizados no banco de dados.
    """
    Base.metadata.create_all(engine)
    if custom_rate_pct is not None:
        factor = compute_cumulative_factor(custom_rates_pct=[custom_rate_pct])
        reference_key = None
    else:
        resolved_months = resolve_reference_months(months)
        factor = compute_cumulative_factor(months=resolved_months)
        reference_key = ",".join(resolved_months)

    logger.info("Fator de reajuste FipeZAP Goiânia calculado: %.6f", factor)

    if dry_run:
        logger.info("[DRY RUN] Pulando atualização FipeZAP no banco de dados.")
        return 0

    with Session() as session:
        repo = ListingRepository(session)
        updated = repo.apply_price_index(
            factor=factor,
            source="fipezap_index",
            reference_key=reference_key,
        )

    logger.info(
        "Reajuste FipeZAP concluído: %d anúncios atualizados e registrados no histórico.",
        updated,
    )

    if publish_hf:
        publish_snapshot_to_hub(repo_id=hf_repo_id)

    return updated


def run_daily_pipeline(
    city_slug: str = "go+goiania",
    concurrency: int = 1,
    max_pages: int = 10,
    dry_run: bool = False,
    fallback_csv: Path | None = None,
    apply_fipezap: bool = False,
    publish_hf: bool = False,
    hf_repo_id: str | None = None,
) -> None:
    """Executa coleta diária incremental, fallback local, deduplicação e sincronização com o banco.

    Quando a coleta ao vivo não retorna registros (ex.: bloqueio WAF HTTP 403/429),
    utiliza o dataset local de fallback de Goiânia para manter o pipeline operacional.

    Args:
        city_slug (str, optional): Slug da cidade/UF alvo. Padrão é ``"go+goiania"``.
        concurrency (int, optional): Limite de concorrência assíncrona. Padrão é 1.
        max_pages (int, optional): Máximo de páginas por partição. Padrão é 10.
        dry_run (bool, optional): Se True, ignora escrita no banco e upload ao HF Hub. Padrão é False.
        fallback_csv (Path | None, optional): Caminho explícito de CSV de fallback.
        apply_fipezap (bool, optional): Se True, aplica fator FipeZAP apenas quando a base
            ainda não possui os registros (evitando regressão de preços já corrigidos no banco).
        publish_hf (bool, optional): Se True, publica o snapshot do banco no Hugging Face Hub ao final.
        hf_repo_id (str | None, optional): ID do repositório de dataset no Hugging Face Hub.
    """
    today_stamp = datetime.now(UTC).strftime("%Y%m%d")
    output_filename = f"zap_daily_{today_stamp}.csv"

    Base.metadata.create_all(engine)
    known_ids: set[str] = set()
    try:
        with Session() as session:
            repo = ListingRepository(session)
            known_ids = repo.get_all_ids()
        logger.info(
            "Carregados %d IDs existentes do banco para parada antecipada.",
            len(known_ids),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Não foi possível pré-carregar IDs do banco: %s", exc)

    logger.info("=== ETAPA 1: Executando Scraper Assíncrono Zap Imóveis ===")
    raw_path = asyncio.run(
        scrape_full_async(
            city_slug=city_slug,
            output_filename=output_filename,
            concurrency=concurrency,
            known_ids=known_ids,
            max_pages=max_pages,
        )
    )

    source_label = "zap_scrape"
    used_fallback = False
    if not raw_path.exists() or raw_path.stat().st_size == 0:
        fallback_path = resolve_fallback_dataset(fallback_csv)
        if fallback_path is None:
            logger.warning("Nenhum anúncio coletado e sem fallback local. Encerrando.")
            return
        logger.warning(
            "Coleta ao vivo bloqueada ou vazia. Usando dataset local de fallback: %s",
            fallback_path,
        )
        raw_path = fallback_path
        source_label = "local_fallback"
        used_fallback = True

    logger.info("=== ETAPA 2: Deduplicação por ID, URL e Assinatura Física ===")
    dedup_filename = f"zap_daily_{today_stamp}_dedup.csv"
    dedup_path = Path("data/processed") / dedup_filename
    deduplicate_dataset(input_file=raw_path, output_file=dedup_path)

    if not dedup_path.exists():
        logger.error("Arquivo deduplicado não encontrado. Encerrando.")
        return

    df = pd.read_csv(dedup_path, low_memory=False)
    if used_fallback and known_ids:
        id_col = "id" if "id" in df.columns else "listing_id"
        if id_col in df.columns:
            before_count = len(df)
            df = df[~df[id_col].astype(str).isin(known_ids)].copy()
            skipped = before_count - len(df)
            if skipped:
                logger.info(
                    "Fallback estático: %d registros já existentes no banco foram filtrados para evitar regressão de preços.",
                    skipped,
                )

    if apply_fipezap and not (used_fallback and known_ids):
        factor = compute_cumulative_factor()
        logger.info(
            "Aplicando fator FipeZAP Goiânia (%.6f) em %d registros.",
            factor,
            len(df),
        )
        df = apply_fipezap_to_dataframe(df, factor)
        source_label = "fipezap_index"
    elif apply_fipezap and used_fallback and known_ids:
        logger.info(
            "Base já populada sob fallback estático; use 'apply-index' para reajuste mensal idempotente sem regredir preços."
        )

    clean_df = df.where(pd.notnull(df), None)
    records = clean_df.to_dict(orient="records")
    logger.info(
        "Carregados %d registros deduplicados para sincronização com o banco.",
        len(records),
    )

    if dry_run:
        logger.info("[DRY RUN] Pulando persistência no banco de dados.")
        return

    logger.info("=== ETAPA 3: Persistência, Deduplicação e Histórico de Preços ===")
    with Session() as session:
        repo = ListingRepository(session)
        inserted_count = repo.add_many(records, source=source_label)

    logger.info(
        "Pipeline diário finalizado! Novos anúncios inseridos no PostgreSQL: %d / %d",
        inserted_count,
        len(records),
    )

    if publish_hf:
        logger.info("=== ETAPA 4: Publicação de Snapshot no Hugging Face Hub ===")
        publish_snapshot_to_hub(repo_id=hf_repo_id)


def main() -> None:
    """Ponto de entrada CLI direto do pipeline diário."""
    parser = argparse.ArgumentParser(
        description="Pipeline diário de coleta e sincronização de imóveis."
    )
    parser.add_argument("--city", default="go+goiania", help="Slug da cidade/UF")
    parser.add_argument(
        "--concurrency", type=int, default=1, help="Limite de concorrência"
    )
    parser.add_argument(
        "--max-pages", type=int, default=10, help="Máximo de páginas por partição"
    )
    parser.add_argument("--dry-run", action="store_true", help="Não grava no banco")
    parser.add_argument(
        "--fallback-csv",
        default=None,
        help="Caminho local de CSV de fallback quando o scraping estiver bloqueado",
    )
    parser.add_argument(
        "--apply-fipezap",
        action="store_true",
        help="Aplica fator de correção FipeZAP Goiânia",
    )
    parser.add_argument(
        "--publish-hf",
        action="store_true",
        help="Publica snapshot atualizado do banco no Hugging Face Dataset Hub",
    )
    parser.add_argument(
        "--hf-repo-id",
        default=None,
        help="Repositório de dataset no Hugging Face Hub",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
    )
    run_daily_pipeline(
        city_slug=args.city,
        concurrency=args.concurrency,
        max_pages=args.max_pages,
        dry_run=args.dry_run,
        fallback_csv=Path(args.fallback_csv) if args.fallback_csv else None,
        apply_fipezap=args.apply_fipezap,
        publish_hf=args.publish_hf,
        hf_repo_id=args.hf_repo_id,
    )


if __name__ == "__main__":
    main()
