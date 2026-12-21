"""Interface de linha de comando (CLI) do microsserviço de ingestão.

Fornece subcomandos para coleta síncrona, coleta assíncrona, coleta via Scrapy,
deduplicação, aplicação do índice FipeZAP, carga de CSV, validação de cobertura
e publicação de snapshot do PostgreSQL no Hugging Face Dataset Hub.
"""

import argparse
import asyncio
import logging
import os
from pathlib import Path
from typing import Any

from logging_config import config_logger
from loguru import logger


def _setup_logging(verbose: bool) -> None:
    """Configura o logger padronizado (Loguru) e o nível do logging padrão."""
    level_name = "DEBUG" if verbose else os.getenv("LOG_LEVEL", "INFO")
    config_logger(level=level_name)
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(level=level, format="%(asctime)s - %(levelname)s - %(message)s")


def cmd_scrape(args: argparse.Namespace) -> None:
    """Executa a coleta síncrona multi-thread."""
    from src.scraping.zap_scraper_sync import scrape_full

    output = scrape_full(
        city_slug=args.city,
        output_filename=args.output,
        max_workers=args.workers,
        delay_range=(args.delay_min, args.delay_max),
    )
    logger.info(f"Coleta concluída. Dataset salvo em: {output.resolve()}")


def cmd_scrape_async(args: argparse.Namespace) -> None:
    """Executa a coleta assíncrona."""
    from src.scraping.zap_scraper_async import scrape_full_async

    output = asyncio.run(
        scrape_full_async(
            city_slug=args.city,
            output_filename=args.output,
            concurrency=args.concurrency,
        )
    )
    logger.info(f"Coleta assíncrona concluída. Dataset salvo em: {output.resolve()}")


def cmd_scrape_scrapy(args: argparse.Namespace) -> None:
    """Executa a coleta via spider Scrapy."""
    from src.scraping.scrapy_spider import run_scrapy_extraction

    output = run_scrapy_extraction(
        city_slug=args.city,
        output_filename=args.output,
        max_pages=args.max_pages,
    )
    logger.info(f"Coleta Scrapy concluída. Dataset salvo em: {output.resolve()}")


def cmd_deduplicate(args: argparse.Namespace) -> None:
    """Executa a deduplicação por ID, URL canônica e assinatura física."""
    from src.data.deduplicator import deduplicate_dataset

    output = deduplicate_dataset(
        input_file=Path(args.input),
        output_file=Path(args.output),
    )
    if output.exists():
        logger.info(f"Deduplicação concluída. Saída salva em: {output.resolve()}")
    else:
        logger.warning(f"Nenhum arquivo gerado em: {output.resolve()}")


def cmd_daily_scrape(args: argparse.Namespace) -> None:
    """Executa o pipeline diário de coleta, fallback local, deduplicação e persistência."""
    from src.pipeline.daily_scrape import run_daily_pipeline

    kwargs: dict[str, Any] = {
        "city_slug": args.city,
        "concurrency": args.concurrency,
        "max_pages": args.max_pages,
        "dry_run": args.dry_run,
    }
    if getattr(args, "fallback_csv", None) is not None:
        kwargs["fallback_csv"] = Path(args.fallback_csv)
    if getattr(args, "apply_fipezap", False):
        kwargs["apply_fipezap"] = True
    if getattr(args, "publish_hf", False):
        kwargs["publish_hf"] = True
    if getattr(args, "hf_repo_id", None) is not None:
        kwargs["hf_repo_id"] = args.hf_repo_id

    run_daily_pipeline(**kwargs)


def cmd_apply_index(args: argparse.Namespace) -> None:
    """Aplica o índice FipeZAP Goiânia aos anúncios no banco e registra histórico."""
    from src.pipeline.daily_scrape import run_fipezap_update

    months = (
        [m.strip() for m in args.months.split(",") if m.strip()]
        if args.months
        else None
    )
    kwargs: dict[str, Any] = {
        "months": months,
        "custom_rate_pct": args.rate,
        "dry_run": args.dry_run,
    }
    if getattr(args, "publish_hf", False):
        kwargs["publish_hf"] = True
    if getattr(args, "hf_repo_id", None) is not None:
        kwargs["hf_repo_id"] = args.hf_repo_id

    updated = run_fipezap_update(**kwargs)
    logger.info(f"Reajuste FipeZAP concluído. Anúncios atualizados: {updated}")


def cmd_publish_snapshot(args: argparse.Namespace) -> None:
    """Exporta snapshot da tabela PostgreSQL em Parquet e publica no Hugging Face Hub."""
    from src.pipeline.publish_snapshot import publish_snapshot_to_hub

    metadata = publish_snapshot_to_hub(
        repo_id=args.repo_id,
        output_dir=Path(args.output_dir),
        dry_run=args.dry_run,
    )
    logger.info(
        f"Snapshot processado com {metadata['total_listings']} anúncios "
        f"(repo: {metadata.get('repo_id') or 'local'})."
    )


def cmd_load_csv(args: argparse.Namespace) -> None:
    """Carrega em lote um dataset CSV existente para o banco de dados."""
    from src.pipeline.load_csv import load_csv_to_db

    load_csv_to_db(csv_file=Path(args.input), chunk_size=args.chunk_size)


def cmd_validate(_args: argparse.Namespace) -> None:
    """Executa a validação de cobertura do dataset local frente ao portal."""
    from src.data.validator import validate_coverage

    validate_coverage()


def build_parser() -> argparse.ArgumentParser:
    """Constrói e configura o parser de argumentos da CLI.

    Returns:
        argparse.ArgumentParser: Instância configurada com todos os subcomandos.
    """
    parser = argparse.ArgumentParser(
        prog="meu-ape",
        description="Pipeline de ingestão, histórico de preços e snapshot de imóveis em Goiânia.",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Habilita logs detalhados (DEBUG)"
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="<command>")

    p_scrape = sub.add_parser("scrape", help="Executa coleta síncrona multi-thread")
    p_scrape.add_argument(
        "--city", default="go+goiania", metavar="SLUG", help="Slug da cidade/UF"
    )
    p_scrape.add_argument(
        "--output",
        default="zap_dataset.csv",
        metavar="FILENAME",
        help="Nome do arquivo CSV de saída",
    )
    p_scrape.add_argument(
        "--workers", type=int, default=1, metavar="N", help="Número de threads"
    )
    p_scrape.add_argument(
        "--delay-min",
        type=float,
        default=3.0,
        dest="delay_min",
        help="Atraso mínimo entre requisições (s)",
    )
    p_scrape.add_argument(
        "--delay-max",
        type=float,
        default=6.0,
        dest="delay_max",
        help="Atraso máximo entre requisições (s)",
    )
    p_scrape.set_defaults(func=cmd_scrape)

    p_async = sub.add_parser("scrape-async", help="Executa coleta assíncrona")
    p_async.add_argument(
        "--city", default="go+goiania", metavar="SLUG", help="Slug da cidade/UF"
    )
    p_async.add_argument(
        "--output",
        default="zap_dataset.csv",
        metavar="FILENAME",
        help="Nome do arquivo CSV de saída",
    )
    p_async.add_argument(
        "--concurrency",
        type=int,
        default=1,
        metavar="N",
        help="Limite de concorrência do semáforo",
    )
    p_async.set_defaults(func=cmd_scrape_async)

    p_scrapy = sub.add_parser(
        "scrape-scrapy", help="Executa coleta via spider Scrapy respeitando robots.txt"
    )
    p_scrapy.add_argument(
        "--city", default="go+goiania", metavar="SLUG", help="Slug da cidade/UF"
    )
    p_scrapy.add_argument(
        "--output",
        default="zap_dataset.csv",
        metavar="FILENAME",
        help="Nome do arquivo CSV de saída",
    )
    p_scrapy.add_argument(
        "--max-pages",
        type=int,
        default=10,
        metavar="N",
        help="Máximo de páginas por partição",
    )
    p_scrapy.set_defaults(func=cmd_scrape_scrapy)

    p_daily = sub.add_parser(
        "daily-scrape",
        help="Executa coleta diária, deduplicação, persistência no banco e snapshot opcional",
    )
    p_daily.add_argument(
        "--city", default="go+goiania", metavar="SLUG", help="Slug da cidade/UF"
    )
    p_daily.add_argument(
        "--concurrency", type=int, default=1, metavar="N", help="Limite de concorrência"
    )
    p_daily.add_argument(
        "--max-pages",
        type=int,
        default=10,
        metavar="N",
        help="Máximo de páginas por partição",
    )
    p_daily.add_argument(
        "--dry-run", action="store_true", help="Não grava no banco nem no HF Hub"
    )
    p_daily.add_argument(
        "--fallback-csv",
        default=None,
        metavar="PATH",
        help="Caminho explícito do CSV local de fallback",
    )
    p_daily.add_argument(
        "--apply-fipezap",
        action="store_true",
        help="Aplica fator de reajuste FipeZAP Goiânia",
    )
    p_daily.add_argument(
        "--publish-hf",
        action="store_true",
        help="Publica snapshot atualizado no Hugging Face Dataset Hub ao finalizar",
    )
    p_daily.add_argument(
        "--hf-repo-id",
        default=None,
        metavar="REPO_ID",
        help="Repositório de dataset no Hugging Face Hub (sobrescreve HF_DATASET_REPO_ID)",
    )
    p_daily.set_defaults(func=cmd_daily_scrape)

    p_index = sub.add_parser(
        "apply-index",
        help="Aplica o índice público FipeZAP Goiânia aos anúncios persistidos",
    )
    p_index.add_argument(
        "--months",
        default=None,
        metavar="YYYY-MM,...",
        help="Meses de referência separados por vírgula da série FipeZAP Goiânia",
    )
    p_index.add_argument(
        "--rate",
        type=float,
        default=None,
        metavar="PCT",
        help="Variação percentual explícita (ex.: 0.83 para +0,83%%)",
    )
    p_index.add_argument(
        "--dry-run", action="store_true", help="Calcula o fator sem alterar o banco"
    )
    p_index.add_argument(
        "--publish-hf",
        action="store_true",
        help="Publica snapshot atualizado no Hugging Face Dataset Hub após o reajuste",
    )
    p_index.add_argument(
        "--hf-repo-id",
        default=None,
        metavar="REPO_ID",
        help="Repositório de dataset no Hugging Face Hub",
    )
    p_index.set_defaults(func=cmd_apply_index)

    p_snapshot = sub.add_parser(
        "publish-snapshot",
        help="Exporta a tabela listings do PostgreSQL em Parquet e publica no Hugging Face Hub",
    )
    p_snapshot.add_argument(
        "--repo-id",
        default=None,
        metavar="REPO_ID",
        help="ID do dataset no Hugging Face Hub (padrão: variável HF_DATASET_REPO_ID)",
    )
    p_snapshot.add_argument(
        "--output-dir",
        default="data/snapshots",
        metavar="DIR",
        help="Diretório local para gravação do Parquet e metadados",
    )
    p_snapshot.add_argument(
        "--dry-run",
        action="store_true",
        help="Gera o snapshot Parquet localmente sem enviar ao Hugging Face Hub",
    )
    p_snapshot.set_defaults(func=cmd_publish_snapshot)

    p_load = sub.add_parser(
        "load-csv", help="Carrega em lote um arquivo CSV existente para o banco"
    )
    p_load.add_argument(
        "--input",
        default="data/processed/zap_dataset_deduplicated.csv",
        metavar="PATH",
        help="Caminho do arquivo CSV de entrada",
    )
    p_load.add_argument(
        "--chunk-size",
        type=int,
        default=2000,
        metavar="N",
        help="Tamanho do lote por transação",
    )
    p_load.set_defaults(func=cmd_load_csv)

    p_dedup = sub.add_parser(
        "deduplicate", help="Remove duplicatas por ID, URL e assinatura física"
    )
    p_dedup.add_argument(
        "--input",
        default="data/raw/zap_dataset.csv",
        metavar="PATH",
        help="Caminho do CSV bruto de entrada",
    )
    p_dedup.add_argument(
        "--output",
        default="data/processed/zap_dataset_deduplicated.csv",
        metavar="PATH",
        help="Caminho do CSV deduplicado de saída",
    )
    p_dedup.set_defaults(func=cmd_dedup_alias)

    p_val = sub.add_parser(
        "validate",
        help="Compara cobertura do dataset local com os totais oficiais do portal",
    )
    p_val.set_defaults(func=cmd_validate)

    return parser


def cmd_dedup_alias(args: argparse.Namespace) -> None:
    """Atalho para ``cmd_deduplicate``."""
    cmd_deduplicate(args)


def main(argv: list[str] | None = None) -> None:
    """Ponto de entrada principal da CLI de ingestão."""
    parser = build_parser()
    args = parser.parse_args(argv)
    _setup_logging(args.verbose)
    args.func(args)


if __name__ == "__main__":
    main()
