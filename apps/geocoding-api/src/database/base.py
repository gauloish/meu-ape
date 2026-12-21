"""Classe base declarativa do SQLAlchemy para os modelos da Geocoding API."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base declarativa compartilhada pelos modelos ORM da Geocoding API."""
