"""Repositório de acesso a dados para anúncios, deduplicação por ID/URL, histórico e exportação."""

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

import pandas as pd
from loguru import logger
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from src.database.models import Listing, ListingPriceHistory
from src.scraping.zap_parser import extract_id_from_url, normalize_url


def _safe_float(val: Any) -> float | None:
    if val is None or pd.isna(val):
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def _safe_int(val: Any) -> int | None:
    if val is None or pd.isna(val):
        return None
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return None


def _safe_str(val: Any) -> str | None:
    if val is None or pd.isna(val):
        return None
    s = str(val).strip()
    return s if s else None


def _parse_scraped_at(raw_scraped: Any) -> datetime:
    """Converte o valor bruto de ``scraped_at`` em um objeto ``datetime``."""
    if isinstance(raw_scraped, str) and not pd.isna(raw_scraped):
        try:
            return datetime.fromisoformat(raw_scraped)
        except (ValueError, TypeError):
            return datetime.now(UTC)
    if isinstance(raw_scraped, datetime):
        return raw_scraped
    return datetime.now(UTC)


class ListingRepository:
    """Repositório para persistência de imóveis, deduplicação por ID/URL e histórico de preços."""

    def __init__(self, session: Session) -> None:
        """Inicializa o repositório com uma sessão ativa do SQLAlchemy.

        Args:
            session (Session): Sessão síncrona do SQLAlchemy.
        """
        self.session = session

    def get_all_ids(self) -> set[str]:
        """Recupera o conjunto de todos os ``listing_id`` persistidos no banco.

        Returns:
            set[str]: Conjunto de identificadores de anúncios.
        """
        stmt = select(Listing.listing_id)
        results = self.session.scalars(stmt).all()
        return set(results)

    def get_all_urls(self) -> set[str]:
        """Recupera o conjunto de todas as URLs normalizadas armazenadas no banco.

        Returns:
            set[str]: Conjunto de URLs canônicas.
        """
        stmt = select(Listing.url).where(Listing.url.is_not(None))
        results = self.session.scalars(stmt).all()
        return {norm for u in results if u and (norm := normalize_url(u)) is not None}

    def export_all_as_records(self) -> list[dict[str, Any]]:
        """Exporta todos os imóveis da tabela ``listings`` como dicionários tabulares.

        Returns:
            list[dict[str, Any]]: Lista de registros pronta para exportação em Parquet/DataFrame.
        """
        stmt = select(Listing).order_by(Listing.listing_id.asc())
        listings = self.session.scalars(stmt).all()
        records: list[dict[str, Any]] = []
        for item in listings:
            records.append(
                {
                    "id": item.listing_id,
                    "titulo": item.titulo,
                    "tipo_imovel": item.tipo_imovel,
                    "url": item.url,
                    "preco": item.preco,
                    "moeda": item.moeda,
                    "condominio": item.condominio,
                    "area_m2": item.area_m2,
                    "quartos": item.quartos,
                    "banheiros": item.banheiros,
                    "vagas": item.vagas,
                    "bairro": item.bairro,
                    "rua": item.rua,
                    "cidade": item.cidade,
                    "estado": item.estado,
                    "pais": item.pais,
                    "aceita_pets": item.aceita_pets,
                    "comodidades": item.comodidades,
                    "fotos_urls": item.fotos_urls,
                    "descricao_completa": item.descricao_completa,
                    "data_publicacao": item.data_publicacao,
                    "data_modificacao": item.data_modificacao,
                    "scraped_at": (
                        item.scraped_at.isoformat() if item.scraped_at else None
                    ),
                }
            )
        return records

    def get_existing_ids(self, listing_ids: Iterable[str]) -> set[str]:
        """Consulta quais identificadores fornecidos já existem no banco de dados.

        Args:
            listing_ids (Iterable[str]): Coleção de IDs a verificar.

        Returns:
            set[str]: Subconjunto de IDs já persistidos.
        """
        ids_list = [str(i) for i in listing_ids if i and not pd.isna(i)]
        if not ids_list:
            return set()

        existing: set[str] = set()
        chunk_size = 500
        for i in range(0, len(ids_list), chunk_size):
            chunk = ids_list[i : i + chunk_size]
            stmt = select(Listing.listing_id).where(Listing.listing_id.in_(chunk))
            results = self.session.scalars(stmt).all()
            existing.update(results)
        return existing

    def get_existing_urls(self, urls: Iterable[str]) -> set[str]:
        """Consulta quais URLs normalizadas fornecidas já existem no banco de dados.

        Args:
            urls (Iterable[str]): Coleção de URLs a verificar.

        Returns:
            set[str]: Subconjunto de URLs normalizadas já persistidas.
        """
        norm_list = [
            norm
            for u in urls
            if u and not pd.isna(u) and (norm := normalize_url(str(u))) is not None
        ]
        if not norm_list:
            return set()

        existing: set[str] = set()
        chunk_size = 500
        for i in range(0, len(norm_list), chunk_size):
            chunk = norm_list[i : i + chunk_size]
            stmt = select(Listing.url).where(Listing.url.in_(chunk))
            results = self.session.scalars(stmt).all()
            for res_url in results:
                if res_url and (norm := normalize_url(res_url)) is not None:
                    existing.add(norm)
        return existing

    def _get_existing_by_ids_or_urls(
        self, listing_ids: Iterable[str], urls: Iterable[str]
    ) -> tuple[dict[str, Listing], dict[str, Listing]]:
        """Carrega entidades ``Listing`` existentes casadas por ID ou URL normalizada."""
        by_id: dict[str, Listing] = {}
        by_url: dict[str, Listing] = {}

        ids_list = [str(i) for i in listing_ids if i]
        chunk_size = 500
        for i in range(0, len(ids_list), chunk_size):
            chunk = ids_list[i : i + chunk_size]
            stmt = select(Listing).where(Listing.listing_id.in_(chunk))
            for obj in self.session.scalars(stmt).all():
                by_id[obj.listing_id] = obj
                if obj.url and (norm := normalize_url(obj.url)):
                    by_url[norm] = obj

        urls_list = [u for u in urls if u and u not in by_url]
        for i in range(0, len(urls_list), chunk_size):
            chunk = urls_list[i : i + chunk_size]
            stmt = select(Listing).where(Listing.url.in_(chunk))
            for obj in self.session.scalars(stmt).all():
                by_id[obj.listing_id] = obj
                if obj.url and (norm := normalize_url(obj.url)):
                    by_url[norm] = obj

        return by_id, by_url

    def add_many(
        self, records: list[dict[str, Any]], source: str = "zap_scrape"
    ) -> int:
        """Insere novos anúncios e registra histórico quando preço ou condomínio mudam.

        Realiza deduplicação intra-lote e contra o banco por ``listing_id`` e URL
        canônica. Em caso de falha de persistência, executa ``rollback()`` explícito.

        Args:
            records (list[dict[str, Any]]): Lista de dicionários de anúncios normalizados.
            source (str, optional): Rótulo de origem gravado no histórico de preços.
                Padrão é ``"zap_scrape"``.

        Returns:
            int: Quantidade de novos imóveis inseridos na tabela ``listings``.

        Raises:
            SQLAlchemyError: Se ocorrer erro transacional durante o commit.
        """
        if not records:
            return 0

        unique_records: dict[str, dict[str, Any]] = {}
        seen_batch_urls: set[str] = set()

        for r in records:
            raw_url = _safe_str(r.get("url"))
            norm_url = normalize_url(raw_url) if raw_url else None
            raw_id = (
                r.get("id")
                or r.get("listing_id")
                or extract_id_from_url(norm_url or raw_url)
            )
            lid = _safe_str(raw_id)
            if not lid:
                continue
            if lid in unique_records:
                continue
            if norm_url and norm_url in seen_batch_urls:
                continue

            enriched = dict(r)
            enriched["_resolved_id"] = lid
            enriched["_resolved_url"] = norm_url or raw_url
            unique_records[lid] = enriched
            if norm_url:
                seen_batch_urls.add(norm_url)

        if not unique_records:
            return 0

        existing_by_id, existing_by_url = self._get_existing_by_ids_or_urls(
            unique_records.keys(), seen_batch_urls
        )

        objs: list[Listing] = []
        history_objs: list[ListingPriceHistory] = []
        updated_existing = False

        for lid, r in unique_records.items():
            resolved_url = r.get("_resolved_url")
            scraped_dt = _parse_scraped_at(r.get("scraped_at"))
            new_price = _safe_float(r.get("preco"))
            new_condo = _safe_float(r.get("condominio"))
            moeda = _safe_str(r.get("moeda")) or "BRL"

            existing = existing_by_id.get(lid) or (
                existing_by_url.get(resolved_url) if resolved_url else None
            )
            if existing is not None:
                price_changed = new_price is not None and (
                    existing.preco is None or abs(existing.preco - new_price) > 1e-2
                )
                condo_changed = new_condo is not None and (
                    existing.condominio is None
                    or abs(existing.condominio - new_condo) > 1e-2
                )
                if price_changed or condo_changed:
                    if price_changed:
                        existing.preco = new_price
                    if condo_changed:
                        existing.condominio = new_condo
                    if mod := _safe_str(r.get("data_modificacao")):
                        existing.data_modificacao = mod
                    existing.scraped_at = scraped_dt

                    effective_price = new_price if price_changed else existing.preco
                    if effective_price is not None:
                        history_objs.append(
                            ListingPriceHistory(
                                listing_id=existing.listing_id,
                                url=existing.url or resolved_url,
                                preco=effective_price,
                                condominio=existing.condominio,
                                moeda=moeda,
                                fonte=source,
                                observed_at=scraped_dt,
                            )
                        )
                    updated_existing = True
                continue

            objs.append(
                Listing(
                    listing_id=lid,
                    titulo=_safe_str(r.get("titulo")),
                    tipo_imovel=_safe_str(r.get("tipo_imovel")),
                    url=resolved_url,
                    preco=new_price,
                    moeda=_safe_str(r.get("moeda")),
                    condominio=new_condo,
                    area_m2=_safe_float(r.get("area_m2")),
                    quartos=_safe_int(r.get("quartos")),
                    banheiros=_safe_int(r.get("banheiros")),
                    vagas=_safe_int(r.get("vagas")),
                    bairro=_safe_str(r.get("bairro")),
                    rua=_safe_str(r.get("rua")),
                    cidade=_safe_str(r.get("cidade")),
                    estado=_safe_str(r.get("estado")),
                    pais=_safe_str(r.get("pais")),
                    aceita_pets=_safe_str(r.get("aceita_pets")),
                    comodidades=_safe_str(r.get("comodidades")),
                    fotos_urls=_safe_str(r.get("fotos_urls")),
                    descricao_completa=_safe_str(r.get("descricao_completa")),
                    data_publicacao=_safe_str(r.get("data_publicacao")),
                    data_modificacao=_safe_str(r.get("data_modificacao")),
                    scraped_at=scraped_dt,
                )
            )
            if new_price is not None:
                history_objs.append(
                    ListingPriceHistory(
                        listing_id=lid,
                        url=resolved_url,
                        preco=new_price,
                        condominio=new_condo,
                        moeda=moeda,
                        fonte=source,
                        observed_at=scraped_dt,
                    )
                )

        if not objs and not history_objs and not updated_existing:
            return 0

        try:
            if objs:
                self.session.add_all(objs)
            if history_objs:
                self.session.add_all(history_objs)
            self.session.commit()
        except SQLAlchemyError:
            self.session.rollback()
            raise

        return len(objs)

    def get_price_history(self, listing_id: str) -> list[ListingPriceHistory]:
        """Retorna o histórico cronológico de preços de um imóvel específico.

        Args:
            listing_id (str): Identificador canônico do anúncio.

        Returns:
            list[ListingPriceHistory]: Entradas ordenadas cronologicamente.
        """
        stmt = (
            select(ListingPriceHistory)
            .where(ListingPriceHistory.listing_id == str(listing_id))
            .order_by(
                ListingPriceHistory.observed_at.asc(), ListingPriceHistory.id.asc()
            )
        )
        return list(self.session.scalars(stmt).all())

    def has_index_reference_applied(self, source_tag: str) -> bool:
        """Verifica se um marcador de reajuste já foi aplicado ao histórico de preços.

        Args:
            source_tag (str): Rótulo único de referência (ex.: ``"fipezap_index:2026-03"``).

        Returns:
            bool: ``True`` se já existir registro gravado com ``fonte == source_tag``.
        """
        stmt = (
            select(ListingPriceHistory.id)
            .where(ListingPriceHistory.fonte == source_tag)
            .limit(1)
        )
        return self.session.scalars(stmt).first() is not None

    def apply_price_index(
        self,
        factor: float,
        source: str = "fipezap_index",
        observed_at: datetime | None = None,
        reference_key: str | None = None,
    ) -> int:
        """Aplica um fator multiplicativo de índice de preços aos imóveis e registra histórico.

        Quando ``reference_key`` é informado (ex.: ``"2026-03"``), compõe um marcador
        idempotente (``"{source}:{reference_key}"``) e impede aplicação duplicada do
        mesmo período sobre a base.

        Args:
            factor (float): Fator multiplicativo de reajuste (ex.: ``1.0083`` para +0,83%).
            source (str, optional): Prefixo de origem gravado no histórico. Padrão é ``"fipezap_index"``.
            observed_at (datetime | None, optional): Data/hora da observação. Padrão é UTC atual.
            reference_key (str | None, optional): Identificador do período de referência para idempotência.
                Padrão é None.

        Returns:
            int: Quantidade de imóveis atualizados (0 se o fator for neutro ou o período já tiver sido aplicado).

        Raises:
            SQLAlchemyError: Se ocorrer erro transacional durante o commit.
        """
        if abs(factor - 1.0) < 1e-9:
            return 0

        source_tag = f"{source}:{reference_key}" if reference_key else source
        if reference_key and self.has_index_reference_applied(source_tag):
            logger.warning(
                f"Índice '{source_tag}' já aplicado anteriormente; pulando para manter idempotência."
            )
            return 0

        ts = observed_at or datetime.now(UTC)
        stmt = select(Listing).where(Listing.preco.is_not(None))
        listings = list(self.session.scalars(stmt).all())
        if not listings:
            return 0

        history_objs: list[ListingPriceHistory] = []
        for listing in listings:
            if listing.preco is None:
                continue
            adjusted_price = round(float(listing.preco) * factor, 2)
            listing.preco = adjusted_price
            listing.scraped_at = ts
            history_objs.append(
                ListingPriceHistory(
                    listing_id=listing.listing_id,
                    url=listing.url,
                    preco=adjusted_price,
                    condominio=listing.condominio,
                    moeda=listing.moeda or "BRL",
                    fonte=source_tag,
                    observed_at=ts,
                )
            )

        try:
            self.session.add_all(history_objs)
            self.session.commit()
        except SQLAlchemyError:
            self.session.rollback()
            raise

        return len(history_objs)
