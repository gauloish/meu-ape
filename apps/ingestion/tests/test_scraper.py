"""Suíte de testes unitários para a orquestração dos scrapers (async, sync e Scrapy)."""

import asyncio
import json
from datetime import date
from pathlib import Path

import scrapy
from scrapy.http import HtmlResponse, Request

from src.data.checkpoint import CheckpointStore
from src.scraping import zap_scraper_async, zap_scraper_sync
from src.scraping.http_client import AsyncHttpClient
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
