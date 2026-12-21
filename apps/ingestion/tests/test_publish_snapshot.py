"""Suíte de testes unitários para exportação e publicação de snapshot no Hugging Face Hub."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
from sqlalchemy.orm import Session, sessionmaker

from src.database import ListingRepository
from src.pipeline import publish_snapshot
from tests.conftest import make_record


@pytest.fixture
def patched_snapshot_db(
    monkeypatch: pytest.MonkeyPatch, db_engine, session_factory: sessionmaker[Session]
):
    """Aponta o módulo publish_snapshot para o banco SQLite em memória."""
    monkeypatch.setattr(publish_snapshot, "engine", db_engine)
    monkeypatch.setattr(publish_snapshot, "Session", session_factory)
    return session_factory


def test_publish_snapshot_dry_run_exports_parquet(tmp_path: Path, patched_snapshot_db):
    """Valida geração local do Parquet e metadados no modo dry-run."""
    with patched_snapshot_db() as session:
        ListingRepository(session).add_many(
            [make_record("1", preco=500000.0), make_record("2", preco=750000.0)]
        )

    metadata = publish_snapshot.publish_snapshot_to_hub(
        output_dir=tmp_path,
        dry_run=True,
    )

    parquet_file = tmp_path / publish_snapshot.SNAPSHOT_PARQUET_REL_PATH
    assert parquet_file.exists()
    assert (tmp_path / publish_snapshot.SNAPSHOT_METADATA_FILENAME).exists()
    assert metadata["total_listings"] == 2

    df = pd.read_parquet(parquet_file)
    assert len(df) == 2
    assert set(df["id"].tolist()) == {"1", "2"}


def test_publish_snapshot_uploads_to_hf_hub(tmp_path: Path, patched_snapshot_db):
    """Valida chamada ao HfApi com repo_type='dataset' e allow_patterns restrito."""
    with patched_snapshot_db() as session:
        ListingRepository(session).add_many([make_record("10", preco=620000.0)])

    with patch("src.pipeline.publish_snapshot.HfApi") as mock_api_cls:
        mock_api = MagicMock()
        mock_api_cls.return_value = mock_api

        metadata = publish_snapshot.publish_snapshot_to_hub(
            repo_id="usuario/meu-ape-dataset",
            token="hf_secret_token",
            output_dir=tmp_path,
            dry_run=False,
        )

        assert metadata["total_listings"] == 1
        mock_api.create_repo.assert_called_once_with(
            repo_id="usuario/meu-ape-dataset",
            repo_type="dataset",
            exist_ok=True,
            token="hf_secret_token",
        )
        mock_api.upload_folder.assert_called_once_with(
            folder_path=str(tmp_path),
            repo_id="usuario/meu-ape-dataset",
            repo_type="dataset",
            token="hf_secret_token",
            allow_patterns=[
                "data/train-00000-of-00001.parquet",
                "snapshot_metadata.json",
            ],
            commit_message="Atualiza snapshot de imóveis (1 registros)",
        )


def test_publish_snapshot_missing_credentials_fails_fast(
    tmp_path: Path, patched_snapshot_db, monkeypatch: pytest.MonkeyPatch
):
    """Garante erro fail-fast quando HF_TOKEN ou HF_DATASET_REPO_ID não são informados."""
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("HF_DATASET_REPO_ID", raising=False)

    with pytest.raises(ValueError, match="HF_TOKEN"):
        publish_snapshot.publish_snapshot_to_hub(
            repo_id="usuario/meu-ape-dataset",
            token=None,
            output_dir=tmp_path,
            dry_run=False,
        )

    with pytest.raises(ValueError, match="HF_DATASET_REPO_ID"):
        publish_snapshot.publish_snapshot_to_hub(
            repo_id=None,
            token="hf_token_valido",
            output_dir=tmp_path,
            dry_run=False,
        )


def test_publish_snapshot_empty_table_raises(tmp_path: Path, patched_snapshot_db):
    """Garante erro explícito ao tentar gerar snapshot de uma tabela listings vazia."""
    with pytest.raises(RuntimeError, match="Nenhum anúncio encontrado"):
        publish_snapshot.publish_snapshot_to_hub(output_dir=tmp_path, dry_run=True)
