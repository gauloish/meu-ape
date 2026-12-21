"""Modelos ORM SQLAlchemy para o cache de geocodificação direta e reversa."""

import json

from sqlalchemy import Float, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.database.base import Base


class GeocodingCache(Base):
    """Registro de cache de geocodificação direta (endereço normalizado -> coordenadas)."""

    __tablename__ = "geocoding_cache"

    address: Mapped[str] = mapped_column(String, primary_key=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    formatted_address: Mapped[str] = mapped_column(String, nullable=False)
    place_id: Mapped[str] = mapped_column(String, nullable=False)

    def __repr__(self) -> str:
        return f"GeocodingCache(address='{self.address}', lat={self.latitude}, lon={self.longitude})"


class ReverseGeocodingCache(Base):
    """Registro de cache de geocodificação reversa (chave de coordenadas -> JSON Nominatim)."""

    __tablename__ = "reverse_geocoding_cache"

    coord_key: Mapped[str] = mapped_column(String, primary_key=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    raw_data_json: Mapped[str] = mapped_column(Text, nullable=False)

    @classmethod
    def make_key(cls, lat: float, lon: float, precision: int = 5) -> str:
        """Gera uma chave textual determinística para um par de coordenadas.

        Args:
            lat (float): Latitude em graus decimais.
            lon (float): Longitude em graus decimais.
            precision (int, optional): Número de casas decimais para arredondamento. Padrão é 5.

        Returns:
            str: String normalizada no formato ``"<lat>,<lon>"``.
        """
        return f"{round(lat, precision):.{precision}f},{round(lon, precision):.{precision}f}"

    def get_data(self) -> dict:
        """Desserializa o payload JSON bruto retornado pelo Nominatim.

        Returns:
            dict: Dicionário com os atributos de endereço armazenados.
        """
        return json.loads(self.raw_data_json)

    def __repr__(self) -> str:
        return f"ReverseGeocodingCache(coord_key='{self.coord_key}')"
