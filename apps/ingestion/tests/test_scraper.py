"""Suíte de testes unitários para a orquestração dos scrapers (async, sync e Scrapy)."""

import asyncio
import json
from datetime import date
from pathlib import Path

import scrapy
from scrapy.http import HtmlResponse, Request

from src.data.checkpoint import CheckpointStore
from src.scraping import zap_scraper_async, zap_scraper_sync
from src.scraping.http_client import AsyncHttpClient, SyncHttpClient
from src.scraping.scrapy_spider import ZapListingSpider
from src.scraping.zap_scraper_async import (
    _listing_matches_date,
    build_search_url,
    extract_listings_from_html,
    make_partition_key,
    scrape_partition,
)


def _html_page(*listing_ids: str) -> str:
    """Gera uma página HTML com um bloco JSON-LD do tipo ItemList."""
    payload = {
        "@type": "ItemList",
        "itemListElement": [
            {
                "item": {
                    "@id": lid,
                    "name": f"Imóvel {lid}",
                    "url": f"https://www.zapimoveis.com.br/imovel/{lid}/",
                }
            }
            for lid in listing_ids
        ],
    }
    return (
        "<html><head>"
        '<script type="application/ld+json">{"@type": "Organization"}</script>'
        '<script type="application/ld+json">not json</script>'
        f'<script type="application/ld+json">{json.dumps(payload)}</script>'
        "</head></html>"
    )


class FakeAsyncClient(AsyncHttpClient):
    """Cliente HTTP assíncrono falso que devolve páginas pré-definidas por número de página."""

    def __init__(self, pages: dict[int, str]) -> None:
        super().__init__(semaphore=asyncio.Semaphore(1))
        self.pages = pages
        self.requested: list[str] = []

    async def get(self, url: str, label: str = "") -> str:
        self.requested.append(url)
        page = int(url.split("pagina=")[1].split("&")[0])
        return self.pages.get(page, "")


async def _no_sleep(*_args, **_kwargs) -> None:
    return None


def test_build_search_url_with_price_bounds():
    """Valida a montagem da URL com paginação e filtros de preço."""
    url = build_search_url("/venda/apartamentos/go+goiania/", 2, 100_000, 200_000)
    assert url == (
        "https://www.zapimoveis.com.br/venda/apartamentos/go+goiania/"
        "?pagina=2&preco-de=100000&preco-ate=200000"
    )


def test_build_search_url_without_upper_bound():
    """Valida a omissão do filtro de preço máximo na última faixa."""
    url = build_search_url("venda/casas/go+goiania", 1, 25_000_000, None)
    assert url.endswith("?pagina=1&preco-de=25000000")


def test_sync_and_async_url_builders_are_equivalent():
    """Valida que os scrapers síncrono e assíncrono geram URLs idênticas."""
    args = ("venda/casas/go+goiania", 3, None, 500_000)
    assert zap_scraper_sync.build_search_url(
        *args
    ) == zap_scraper_async.build_search_url(*args)


def test_extract_listings_from_html_ignores_other_blocks():
    """Valida que apenas blocos ItemList válidos geram anúncios."""
    listings = extract_listings_from_html(_html_page("1", "2"))
    assert [item["id"] for item in listings] == ["1", "2"]


def test_extract_listings_from_html_empty():
    """Valida o retorno vazio para HTML vazio ou sem JSON-LD."""
    assert extract_listings_from_html("") == []
    assert extract_listings_from_html("<html></html>") == []
    assert zap_scraper_sync.extract_listings_from_html("") == []


def test_listing_matches_date():
    """Valida a comparação de data de publicação/modificação com a data alvo."""
    target = date(2026, 11, 1)
    assert _listing_matches_date({"data_publicacao": "2026-11-01T08:00:00Z"}, target)
    assert _listing_matches_date(
        {"data_publicacao": "lixo", "data_modificacao": "2026-11-01"}, target
    )
    assert not _listing_matches_date({"data_publicacao": "2026-10-01"}, target)
    assert not _listing_matches_date({}, target)


def test_scrape_partition_stops_on_empty_page(workdir: Path, monkeypatch):
    """Valida que a paginação para quando uma página não retorna anúncios."""
    monkeypatch.setattr(zap_scraper_async.asyncio, "sleep", _no_sleep)
    client = FakeAsyncClient({1: _html_page("1", "2"), 2: _html_page("3")})
    store = CheckpointStore(output_path=workdir / "out.csv", buffer_size=100)

    asyncio.run(
        scrape_partition(
            client,
            store,
            asyncio.Lock(),
            "venda/casas/go+goiania",
            None,
            None,
            max_pages=10,
        )
    )

    assert len(client.requested) == 3
    assert store.seen_ids == {"1", "2", "3"}


def test_scrape_partition_stops_when_page_is_fully_known(workdir: Path, monkeypatch):
    """Valida a interrupção antecipada quando todos os anúncios da página já existem no banco."""
    monkeypatch.setattr(zap_scraper_async.asyncio, "sleep", _no_sleep)
    client = FakeAsyncClient(
        {1: _html_page("1"), 2: _html_page("2"), 3: _html_page("3")}
    )
    store = CheckpointStore(output_path=workdir / "out.csv", buffer_size=100)

    asyncio.run(
        scrape_partition(
            client,
            store,
            asyncio.Lock(),
            "venda/casas/go+goiania",
            None,
            None,
            known_ids={"1", "2"},
            max_pages=10,
        )
    )

    assert len(client.requested) == 2
    assert store.seen_ids == {"1"}


def test_scrape_partition_resumes_from_recorded_page(workdir: Path, monkeypatch):
    """Valida que a paginação retoma a partir da última página processada no checkpoint."""
    monkeypatch.setattr(zap_scraper_async.asyncio, "sleep", _no_sleep)
    client = FakeAsyncClient(
        {1: _html_page("1"), 2: _html_page("2"), 3: _html_page("3")}
    )
    store = CheckpointStore(output_path=workdir / "out.csv", buffer_size=100)
    pkey = make_partition_key("venda/casas/go+goiania", None, None)
    store.record_progress(pkey, page=2, completed=False)

    asyncio.run(
        scrape_partition(
            client,
            store,
            asyncio.Lock(),
            "venda/casas/go+goiania",
            None,
            None,
            max_pages=3,
        )
    )

    assert len(client.requested) == 1
    assert "pagina=3" in client.requested[0]
    assert store.is_partition_completed(pkey)


def test_scrape_partition_does_not_complete_when_blocked(workdir: Path, monkeypatch):
    """Garante que partições bloqueadas (HTTP 403/429) não são marcadas como concluídas."""
    monkeypatch.setattr(zap_scraper_async.asyncio, "sleep", _no_sleep)
    client = FakeAsyncClient({})
    client.last_status_code = 403
    store = CheckpointStore(output_path=workdir / "out.csv", buffer_size=100)
    pkey = make_partition_key("venda/casas/go+goiania", None, None)

    asyncio.run(
        scrape_partition(
            client,
            store,
            asyncio.Lock(),
            "venda/casas/go+goiania",
            None,
            None,
            max_pages=5,
        )
    )

    assert not store.is_partition_completed(pkey)


def test_scrape_partition_respects_max_pages(workdir: Path, monkeypatch):
    """Valida o limite de páginas por partição."""
    monkeypatch.setattr(zap_scraper_async.asyncio, "sleep", _no_sleep)
    client = FakeAsyncClient({p: _html_page(str(p)) for p in range(1, 20)})
    store = CheckpointStore(output_path=workdir / "out.csv", buffer_size=100)

    asyncio.run(
        scrape_partition(
            client,
            store,
            asyncio.Lock(),
            "venda/casas/go+goiania",
            None,
            None,
            max_pages=3,
        )
    )

    assert len(client.requested) == 3


def test_scrapy_spider_parses_pages_and_records_blocks(workdir: Path):
    """Valida que o spider Scrapy extrai itens JSON-LD, agenda próxima página e registra bloqueios 403."""
    store = CheckpointStore(output_path=workdir / "scrapy.csv", buffer_size=10)
    spider = ZapListingSpider(
        store=store,
        categories=["casas"],
        price_ranges=[(0, 100_000)],
        max_pages=2,
    )

    initial_reqs = list(spider.start_requests())
    assert len(initial_reqs) == 1
    first_req = initial_reqs[0]
    assert "pagina=1" in first_req.url

    resp1 = HtmlResponse(
        url=first_req.url,
        status=200,
        body=_html_page("101"),
        encoding="utf-8",
        request=first_req,
    )
    outputs = list(spider.parse_search_page(resp1))
    items = [o for o in outputs if isinstance(o, dict)]
    next_reqs = [o for o in outputs if isinstance(o, scrapy.Request)]

    assert len(items) == 1
    assert items[0]["id"] == "101"
    assert len(next_reqs) == 1
    assert "pagina=2" in next_reqs[0].url

    # Simula bloqueio WAF HTTP 403 na página 2
    block_req = Request(url=next_reqs[0].url, meta=next_reqs[0].meta)
    resp_blocked = HtmlResponse(
        url=block_req.url,
        status=403,
        body="<html><title>Just a moment...</title></html>",
        encoding="utf-8",
        request=block_req,
    )
    blocked_outputs = list(spider.parse_search_page(resp_blocked))
    assert blocked_outputs == []
    assert len(spider.blocked_events) == 1
    assert spider.blocked_events[0]["status"] == 403
    assert spider.blocked_events[0]["is_waf_challenge"] is True


def _html_page_without_ids(count: int) -> str:
    """Gera página JSON-LD com anúncios válidos porém sem campo @id ou ID na URL."""
    payload = {
        "@type": "ItemList",
        "itemListElement": [
            {
                "item": {
                    "name": f"Imóvel sem ID {i}",
                    "url": f"https://www.zapimoveis.com.br/imovel/sem-codigo-{i}/",
                }
            }
            for i in range(count)
        ],
    }
    return (
        "<html><head>"
        f'<script type="application/ld+json">{json.dumps(payload)}</script>'
        "</head></html>"
    )


def test_scrape_partition_does_not_stop_when_listings_have_no_ids(
    workdir: Path, monkeypatch
):
    """Regressão: páginas sem campo id não devem disparar parada antecipada por known_ids."""
    monkeypatch.setattr(zap_scraper_async.asyncio, "sleep", _no_sleep)
    client = FakeAsyncClient(
        {
            1: _html_page("1"),
            2: _html_page_without_ids(1),
            3: _html_page("3"),
        }
    )
    store = CheckpointStore(output_path=workdir / "out.csv", buffer_size=100)

    asyncio.run(
        scrape_partition(
            client,
            store,
            asyncio.Lock(),
            "venda/casas/go+goiania",
            None,
            None,
            known_ids={"1"},
            max_pages=3,
        )
    )

    assert len(client.requested) == 3
    assert "3" in store.seen_ids


def test_sync_scrape_partition_lifecycle_and_block_handling(workdir: Path, monkeypatch):
    """Valida paginação síncrona: conclusão em página vazia, retomada e preservação em bloqueio 403."""
    import threading

    monkeypatch.setattr(zap_scraper_sync.time, "sleep", lambda *_args: None)

    class FakeSyncClient(SyncHttpClient):
        def __init__(self, pages: dict[int, str], blocked: bool = False) -> None:
            super().__init__()
            self.pages = pages
            self.requested: list[str] = []
            self.last_status_code = 403 if blocked else 200

        def get(self, url: str) -> str:
            self.requested.append(url)
            page = int(url.split("pagina=")[1].split("&")[0])
            return self.pages.get(page, "")

    store = CheckpointStore(output_path=workdir / "sync.csv", buffer_size=2)
    lock = threading.Lock()
    pkey = make_partition_key("venda/casas/go+goiania", 0, 500_000)

    # 1. Bloqueio 403 não marca partição como concluída
    blocked_client = FakeSyncClient({}, blocked=True)
    zap_scraper_sync.scrape_partition(
        blocked_client,
        store,
        lock,
        "venda/casas/go+goiania",
        0,
        500_000,
        delay_range=(0.0, 0.0),
    )
    assert not store.is_partition_completed(pkey)

    # 2. Execução bem-sucedida até página vazia marca partição como concluída
    ok_client = FakeSyncClient({1: _html_page("10", "11"), 2: _html_page("12")})
    zap_scraper_sync.scrape_partition(
        ok_client,
        store,
        lock,
        "venda/casas/go+goiania",
        0,
        500_000,
        delay_range=(0.0, 0.0),
    )
    assert store.seen_ids == {"10", "11", "12"}
    assert store.is_partition_completed(pkey)

    # 3. Partição já concluída é ignorada
    skipped_client = FakeSyncClient({1: _html_page("99")})
    zap_scraper_sync.scrape_partition(
        skipped_client,
        store,
        lock,
        "venda/casas/go+goiania",
        0,
        500_000,
        delay_range=(0.0, 0.0),
    )
    assert skipped_client.requested == []


def test_sync_scrape_full_writes_csv(workdir: Path, monkeypatch):
    """Valida orquestração completa do scraper síncrono com flush final em CSV."""
    import pandas as pd

    monkeypatch.setattr(zap_scraper_sync.time, "sleep", lambda *_args: None)
    monkeypatch.setattr(zap_scraper_sync, "PROPERTY_CATEGORIES", ["casas"])
    monkeypatch.setattr(zap_scraper_sync, "PRICE_RANGES", [(0, 300_000)])

    class FakeSyncHttpClient:
        def __init__(self) -> None:
            self.last_status_code = 200

        @property
        def is_blocked(self) -> bool:
            return False

        def get(self, url: str) -> str:
            if "pagina=1" in url:
                return _html_page("701", "702")
            return ""

    monkeypatch.setattr(zap_scraper_sync, "SyncHttpClient", FakeSyncHttpClient)

    output_path = zap_scraper_sync.scrape_full(
        output_filename="sync_full.csv",
        delay_range=(0.0, 0.0),
        max_workers=1,
    )
    assert output_path.exists()
    df = pd.read_csv(output_path)
    assert sorted(df["id"].astype(str).tolist()) == ["701", "702"]


def test_scrapy_spider_skips_completed_handles_404_and_stops_on_known(workdir: Path):
    """Valida skip de partições concluídas, encerramento em 404/vazio e parada por known_urls/ids."""
    store = CheckpointStore(output_path=workdir / "scrapy_extra.csv", buffer_size=10)
    completed_key = make_partition_key("venda/casas/go+goiania", 0, 100_000)
    store.record_progress(completed_key, page=1, completed=True)

    high_page_key = make_partition_key("venda/casas/go+goiania", 100_000, 200_000)
    store.record_progress(high_page_key, page=5, completed=False)

    spider = ZapListingSpider(
        store=store,
        categories=["casas"],
        price_ranges=[(0, 100_000), (100_000, 200_000), (200_000, 300_000)],
        max_pages=3,
        known_ids={"500"},
        known_urls={"https://www.zapimoveis.com.br/imovel/500/"},
    )

    reqs = list(spider.start_requests())
    assert len(reqs) == 1
    assert "preco-de=200000" in reqs[0].url

    # HTTP 404 marca partição como concluída
    resp_404 = HtmlResponse(
        url=reqs[0].url, status=404, body="", encoding="utf-8", request=reqs[0]
    )
    assert list(spider.parse_search_page(resp_404)) == []
    assert store.is_partition_completed(reqs[0].meta["partition_key"])

    # Página 2 com todos os anúncios já conhecidos interrompe a partição
    req_p2 = Request(
        url="https://www.zapimoveis.com.br/venda/casas/go+goiania/?pagina=2",
        meta={
            "search_path": "venda/casas/go+goiania",
            "price_min": 300_000,
            "price_max": 400_000,
            "page": 2,
            "partition_key": "venda/casas/go+goiania:300000:400000",
        },
    )
    resp_known = HtmlResponse(
        url=req_p2.url,
        status=200,
        body=_html_page("500"),
        encoding="utf-8",
        request=req_p2,
    )
    assert list(spider.parse_search_page(resp_known)) == []
    assert store.is_partition_completed("venda/casas/go+goiania:300000:400000")

    # Regressão: página 2 com anúncios sem ID não deve encerrar por known_ids
    spider_ids_only = ZapListingSpider(
        store=store,
        categories=["casas"],
        price_ranges=[(400_000, 500_000)],
        max_pages=3,
        known_ids={"500"},
    )
    req_no_id = Request(
        url="https://www.zapimoveis.com.br/venda/casas/go+goiania/?pagina=2",
        meta={
            "search_path": "venda/casas/go+goiania",
            "price_min": 400_000,
            "price_max": 500_000,
            "page": 2,
            "partition_key": "venda/casas/go+goiania:400000:500000",
        },
    )
    resp_no_id = HtmlResponse(
        url=req_no_id.url,
        status=200,
        body=_html_page_without_ids(1),
        encoding="utf-8",
        request=req_no_id,
    )
    outputs = list(spider_ids_only.parse_search_page(resp_no_id))
    assert any(isinstance(o, scrapy.Request) for o in outputs)
