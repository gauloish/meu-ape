"""Publicação de snapshot atualizado da tabela PostgreSQL no Hugging Face Hub.

Exporta todos os anúncios persistidos na tabela ``listings`` (PostgreSQL/Supabase)
para um arquivo Parquet padronizado (``data/train-00000-of-00001.parquet``) acompanhado
de metadados (``snapshot_metadata.json``) e publica o dataset no Hugging Face Hub
para consumo direto pelo ``ml-worker``.
"""

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
from dotenv import load_dotenv
from huggingface_hub import HfApi
from loguru import logger

from src.database import Base, ListingRepository, Session, engine

load_dotenv()

SNAPSHOT_PARQUET_REL_PATH = Path("data") / "train-00000-of-00001.parquet"
SNAPSHOT_METADATA_FILENAME = "snapshot_metadata.json"
DEFAULT_SNAPSHOT_DIR = Path("data") / "snapshots"


def export_listings_to_parquet(
    output_dir: Path = DEFAULT_SNAPSHOT_DIR,
) -> tuple[Path, int]:
    """Exporta todos os imóveis da tabela ``listings`` para um arquivo Parquet.

    Args:
        output_dir (Path, optional): Diretório base onde o snapshot será gravado.
            Padrão é ``data/snapshots``.

    Returns:
        tuple[Path, int]: Tupla contendo o caminho do Parquet gerado e o total de registros exportados.

    Raises:
        RuntimeError: Se a tabela ``listings`` estiver vazia e não houver dados para publicar.
    """
    Base.metadata.create_all(engine)

    with Session() as session:
        repo = ListingRepository(session)
        records = repo.export_all_as_records()

    if not records:
        raise RuntimeError(
            "Nenhum anúncio encontrado na tabela 'listings' para gerar snapshot."
        )

    base_dir = Path(output_dir)
    parquet_path = base_dir / SNAPSHOT_PARQUET_REL_PATH
    parquet_path.parent.mkdir(parents=True, exist_ok=True)

    df = pd.DataFrame(records)
    df.to_parquet(parquet_path, index=False, engine="pyarrow")

    logger.info(
        f"Snapshot Parquet gerado com {len(df)} anúncios em: {parquet_path.resolve()}"
    )
    return parquet_path, len(df)


def publish_snapshot_to_hub(
    repo_id: str | None = None,
    token: str | None = None,
    output_dir: Path = DEFAULT_SNAPSHOT_DIR,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Exporta o snapshot atualizado do PostgreSQL e publica no Hugging Face Dataset Hub.

    Args:
        repo_id (str | None, optional): ID do repositório de dataset no Hugging Face Hub
            (ex.: ``"usuario/meu-ape-dataset"``). Se omitido, lê ``HF_DATASET_REPO_ID``.
        token (str | None, optional): Token de escrita no Hugging Face Hub. Se omitido,
            lê ``HF_TOKEN``.
        output_dir (Path, optional): Diretório local temporário/de saída dos artefatos.
            Padrão é ``data/snapshots``.
        dry_run (bool, optional): Quando True, gera o Parquet e metadados localmente sem
            enviar ao Hugging Face Hub. Padrão é False.

    Returns:
        dict[str, Any]: Dicionário de metadados do snapshot gerado/publicado.

    Raises:
        ValueError: Se ``dry_run=False`` e ``repo_id`` ou ``HF_TOKEN`` estiverem ausentes.
        RuntimeError: Se a tabela ``listings`` não contiver registros.
    """
    resolved_repo_id = repo_id or os.getenv("HF_DATASET_REPO_ID") or None
    resolved_token = token or os.getenv("HF_TOKEN") or None

    if not dry_run:
        if not resolved_token:
            raise ValueError(
                "Token do Hugging Face não encontrado em 'token' ou na variável de ambiente 'HF_TOKEN'."
            )
        if not resolved_repo_id:
            raise ValueError(
                "Repositório de dataset não informado em 'repo_id' ou na variável de ambiente 'HF_DATASET_REPO_ID'."
            )

    base_dir = Path(output_dir)
    parquet_path, total_rows = export_listings_to_parquet(output_dir=base_dir)

    metadata: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(),
        "total_listings": total_rows,
        "parquet_file": SNAPSHOT_PARQUET_REL_PATH.as_posix(),
        "repo_id": resolved_repo_id,
        "source": "postgresql_listings",
    }

    metadata_path = base_dir / SNAPSHOT_METADATA_FILENAME
    metadata_path.write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    if dry_run:
        logger.info(
            f"[DRY RUN] Snapshot gerado localmente ({total_rows} anúncios) sem upload ao HF Hub: {parquet_path}"
        )
        return metadata

    assert resolved_repo_id is not None
    assert resolved_token is not None

    logger.info(
        f"Publicando snapshot ({total_rows} anúncios) no Hugging Face Dataset Hub: {resolved_repo_id}"
    )

    api = HfApi()
    api.create_repo(
        repo_id=resolved_repo_id,
        repo_type="dataset",
        exist_ok=True,
        token=resolved_token,
    )
    api.upload_folder(
        folder_path=str(base_dir),
        repo_id=resolved_repo_id,
        repo_type="dataset",
        token=resolved_token,
        allow_patterns=[
            SNAPSHOT_PARQUET_REL_PATH.as_posix(),
            SNAPSHOT_METADATA_FILENAME,
        ],
        commit_message=f"Atualiza snapshot de imóveis ({total_rows} registros)",
    )

    logger.info("Publicação do snapshot no Hugging Face Hub concluída com sucesso.")
    return metadata
