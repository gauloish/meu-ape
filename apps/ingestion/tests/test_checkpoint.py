"""Suíte de testes unitários para o armazenamento incremental em CSV (CheckpointStore)."""

import asyncio
from pathlib import Path

import pandas as pd

from src.data.checkpoint import CheckpointStore


def test_add_many_ignores_duplicates_and_missing_ids(tmp_path: Path):
    """Valida que IDs repetidos ou vazios não entram no buffer."""
    store = CheckpointStore(output_path=tmp_path / "out.csv", buffer_size=10)

    added = store.add_many(
        [{"id": "1"}, {"id": "1"}, {"id": ""}, {"titulo": "sem id"}, {"id": "2"}]
    )

    assert added == 2
    assert store.total_seen == 2
    assert not store.is_new("1")
    assert store.is_new("3")


def test_add_many_deduplicates_by_canonical_url(tmp_path: Path):
    """Valida que anúncios com a mesma URL canônica (mesmo com IDs distintos) são deduplicados."""
    store = CheckpointStore(output_path=tmp_path / "out.csv", buffer_size=10)

    added = store.add_many(
        [
            {"id": "1", "url": "https://www.zapimoveis.com.br/imovel/apto-id-1/?src=a"},
            {"id": "99", "url": "https://www.zapimoveis.com.br/imovel/apto-id-1/"},
            {"url": "https://www.zapimoveis.com.br/imovel/casa-id-250/"},
        ]
    )

    assert added == 2
    assert store.seen_ids == {"1", "250"}
    assert not store.is_new_url("https://www.zapimoveis.com.br/imovel/apto-id-1/")
    assert store.is_new_url("https://www.zapimoveis.com.br/imovel/outro-id-999/")


def test_partition_progress_persistence_and_resumption(tmp_path: Path):
    """Valida a persistência e retomada do estado de paginação por partição."""
    output = tmp_path / "out.csv"
    store = CheckpointStore(output_path=output, buffer_size=10)

    assert store.get_resume_page("venda/casas/go+goiania:0:100000") == 1
    assert not store.is_partition_completed("venda/casas/go+goiania:0:100000")

    store.record_progress("venda/casas/go+goiania:0:100000", page=4, completed=False)
    store.record_progress(
        "venda/apartamentos/go+goiania:0:100000", page=10, completed=True
    )
    store.flush_sync()

    resumed = CheckpointStore(output_path=output, buffer_size=10)
    assert resumed.get_resume_page("venda/casas/go+goiania:0:100000") == 5
    assert not resumed.is_partition_completed("venda/casas/go+goiania:0:100000")
    assert resumed.is_partition_completed("venda/apartamentos/go+goiania:0:100000")


def test_buffer_full(tmp_path: Path):
    """Valida o sinalizador de buffer cheio."""
    store = CheckpointStore(output_path=tmp_path / "out.csv", buffer_size=2)
    store.add_many([{"id": "1"}])
    assert not store.buffer_full
    store.add_many([{"id": "2"}])
    assert store.buffer_full


def test_flush_sync_writes_header_once_and_appends(tmp_path: Path):
    """Valida que flushes sucessivos anexam linhas mantendo um único cabeçalho."""
    output = tmp_path / "out.csv"
    store = CheckpointStore(output_path=output, buffer_size=10)

    store.add_many([{"id": "1", "preco": 10}])
    store.flush_sync()
    store.add_many([{"id": "2", "preco": 20}])
    store.flush_sync()
    store.flush_sync()

    df = pd.read_csv(output)
    assert df["id"].tolist() == [1, 2]
    assert not store.buffer_full


def test_flush_async_respects_force_flag(tmp_path: Path):
    """Valida que o flush assíncrono só escreve com buffer cheio ou quando forçado."""
    output = tmp_path / "out.csv"
    store = CheckpointStore(output_path=output, buffer_size=5)
    store.add_many([{"id": "1"}])

    asyncio.run(store.flush_async())
    assert not output.exists()

    asyncio.run(store.flush_async(force=True))
    assert output.exists()


def test_resumes_ids_from_existing_file(tmp_path: Path):
    """Valida a retomada dos IDs e URLs já gravados em uma execução anterior."""
    output = tmp_path / "out.csv"
    pd.DataFrame(
        {
            "id": [10, 20],
            "url": [
                "https://www.zapimoveis.com.br/imovel/10/",
                "https://www.zapimoveis.com.br/imovel/20/",
            ],
            "preco": [1, 2],
        }
    ).to_csv(output, index=False)

    store = CheckpointStore(output_path=output)

    assert store.seen_ids == {"10", "20"}
    assert "https://www.zapimoveis.com.br/imovel/10/" in store.seen_urls
    assert store.add_many([{"id": "10"}, {"id": "30"}]) == 1


def test_creates_parent_directory(tmp_path: Path):
    """Valida a criação automática do diretório de saída."""
    output = tmp_path / "data" / "raw" / "out.csv"
    CheckpointStore(output_path=output)
    assert output.parent.is_dir()


def test_flush_sync_preserves_fixed_column_schema_across_flushes(tmp_path: Path):
    """Garante que flushes subsequentes com chaves reordenadas ou extras preservam o schema CSV."""
    output = tmp_path / "schema.csv"
    store = CheckpointStore(output_path=output, buffer_size=10)

    store.add_many([{"id": "1", "preco": 100.0, "bairro": "Bueno"}])
    store.flush_sync()

    # Segundo flush com chaves em ordem diferente, campo ausente e campo extra
    store.add_many([{"bairro": "Oeste", "id": "2", "campo_extra": "ignorado"}])
    store.flush_sync()

    df = pd.read_csv(output)
    assert list(df.columns) == ["id", "preco", "bairro"]
    assert df["id"].tolist() == [1, 2]
    assert df["bairro"].tolist() == ["Bueno", "Oeste"]
    assert pd.isna(df["preco"].iloc[1])
