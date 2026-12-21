"""Classe base declarativa do SQLAlchemy para o esquema de banco da ingestão."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base declarativa compartilhada pelos modelos ORM da aplicação de ingestão."""
