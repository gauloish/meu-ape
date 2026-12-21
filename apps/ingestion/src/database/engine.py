"""Fábrica de engine SQLAlchemy com suporte a PostgreSQL (Supabase/Neon) e fallback SQLite.

A resolução da engine segue a seguinte ordem de prioridade:
1. Variável de ambiente ``DATABASE_URL`` (conexão PostgreSQL em produção/Supabase).
2. Arquivo SQLite local em ``data/cache/ingestion.db`` (fallback de desenvolvimento).

A ``DATABASE_URL`` é normalizada automaticamente para o driver ``postgresql+psycopg://``
compatível com psycopg v3 e SQLAlchemy 2.x.
"""

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import Engine, create_engine

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _build_engine() -> Engine:
    """Constrói a engine SQLAlchemy a partir do ambiente ou fallback SQLite local.

    Returns:
        Engine: Instância configurada da engine SQLAlchemy.
    """
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        if database_url.startswith("postgres://"):
            database_url = database_url.replace(
                "postgres://", "postgresql+psycopg://", 1
            )
        elif (
            database_url.startswith("postgresql://") and "+psycopg" not in database_url
        ):
            database_url = database_url.replace(
                "postgresql://", "postgresql+psycopg://", 1
            )
        return create_engine(database_url, pool_pre_ping=True)

    # Fallback SQLite local para desenvolvimento e testes offline
    db_path = PROJECT_ROOT / "data" / "cache" / "ingestion.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return create_engine(f"sqlite:///{db_path}")


engine = _build_engine()
