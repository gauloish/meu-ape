"""Orquestrador síncrono multi-thread para coleta de anúncios com retomada por partição."""

import logging
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from tqdm import tqdm

from src.data.checkpoint import CheckpointStore
from src.scraping.config import (
    DEFAULT_BUSINESS_TYPE,
    DEFAULT_CITY_SLUG,
    DEFAULT_OUTPUT_FILENAME,
    MAX_PAGES_PER_PARTITION,
    PRICE_RANGES,
    PROPERTY_CATEGORIES,
)
from src.scraping.http_client import SyncHttpClient
from src.scraping.zap_scraper_async import (
    build_search_url,
    extract_listings_from_html,
    make_partition_key,
)

logger = logging.getLogger(__name__)


def scrape_partition(
    client: SyncHttpClient,
    store: CheckpointStore,
    lock: threading.Lock,
    search_path: str,
    price_min: int | None,
    price_max: int | None,
    delay_range: tuple[float, float] = (3.0, 6.0),
) -> None:
    """Itera sobre a paginação de uma partição de categoria e faixa de preço.

    Args:
        client (SyncHttpClient): Cliente HTTP síncrono thread-safe.
        store (CheckpointStore): Armazenamento incremental com controle de retomada.
        lock (threading.Lock): Lock para sincronizar escrita em ``store``.
        search_path (str): Caminho de busca (transação/categoria/cidade).
        price_min (int | None): Limite inferior de preço.
        price_max (int | None): Limite superior de preço.
        delay_range (tuple[float, float], optional): Intervalo de espera entre páginas em segundos.
            Padrão é ``(3.0, 6.0)``.
    """
    parts = [p for p in search_path.strip("/").split("/") if p]
    label = parts[1] if len(parts) >= 2 else parts[-1]
    partition_key = make_partition_key(search_path, price_min, price_max)

    with lock:
        if store.is_partition_completed(partition_key):
            return
        start_page = store.get_resume_page(partition_key)

    for page in range(start_page, MAX_PAGES_PER_PARTITION + 1):
        url = build_search_url(search_path, page, price_min, price_max)
        html = client.get(url)
        listings = extract_listings_from_html(html)

        if not listings:
            if client.is_blocked:
                logger.warning(
                    "[%s] Página %d bloqueada (HTTP %s) — partição mantida pendente para retomada.",
                    label,
                    page,
                    client.last_status_code,
                )
                break
            with lock:
                store.record_progress(partition_key, page, completed=True)
            break

        with lock:
            new_count = store.add_many(listings)
            store.record_progress(
                partition_key, page, completed=(page >= MAX_PAGES_PER_PARTITION)
            )
            if store.buffer_full:
                store.flush_sync()

        if new_count:
            logger.info(
                "[%s] Page %d: +%d new listings (Total: %d)",
                label,
                page,
                new_count,
                store.total_seen,
            )
        else:
            logger.info(
                "[%s] Page %d: %d listings already existing.",
                label,
                page,
                len(listings),
            )

        time.sleep(random.uniform(*delay_range))


def scrape_full(
    city_slug: str = DEFAULT_CITY_SLUG,
    business_type: str = DEFAULT_BUSINESS_TYPE,
    output_filename: str = DEFAULT_OUTPUT_FILENAME,
    delay_range: tuple[float, float] = (3.0, 6.0),
    max_workers: int = 1,
) -> Path:
    """Execute full extraction across all property categories and price partitions.

    Args:
        city_slug: Target city and state slug string.
        business_type: Transaction type slug (e.g., 'venda').
        output_filename: Destination CSV filename.
        delay_range: Politeness delay range between page requests.
        max_workers: Thread pool concurrency limit.

    Returns:
        Path to the output CSV file.
    """
    output_path = Path("data/raw") / output_filename
    store = CheckpointStore(output_path=output_path)
    client = SyncHttpClient()
    lock = threading.Lock()

    partitions: list[tuple] = [
        (f"{business_type}/{cat}/{city_slug}", p_min, p_max)
        for cat in PROPERTY_CATEGORIES
        for p_min, p_max in PRICE_RANGES
    ]

    logger.info(
        "Starting synchronous extractor (%d workers | %d partitions)",
        max_workers,
        len(partitions),
    )

    with (
        tqdm(total=len(partitions), desc="Partition Progress") as pbar,
        ThreadPoolExecutor(max_workers=max_workers) as executor,
    ):
        futures = {
            executor.submit(
                scrape_partition,
                client,
                store,
                lock,
                path,
                p_min,
                p_max,
                delay_range,
            ): path
            for path, p_min, p_max in partitions
        }
        for future in as_completed(futures):
            pbar.update(1)
            try:
                future.result()
            except Exception as exc:  # noqa: BLE001
                logger.warning("Error in partition %s: %s", futures[future], exc)

    with lock:
        store.flush_sync()

    logger.info(
        "Extraction completed: %d total unique listings saved to %s",
        store.total_seen,
        output_path.resolve(),
    )
    return output_path
