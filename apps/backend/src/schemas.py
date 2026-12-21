"""Schemas de validação e serialização de dados (Pydantic) para a API de inferência."""

import math
from typing import Literal, Self

from ml_core.preprocessing.constants import (
    MAX_LATITUDE,
    MAX_LONGITUDE,
    MIN_LATITUDE,
    MIN_LONGITUDE,
)
from pydantic import BaseModel, Field, field_validator, model_validator


class InferenceRequest(BaseModel):
    """Schema de entrada para inferência de preço de venda de um imóvel em Goiânia."""

    # Variáveis Textuais
    tipo_imovel: Literal[
        "apartamento", "casa", "cobertura", "sobrado", "flat", "studio", "outro"
    ] = Field(description="Tipo do imóvel (apartamento, casa, cobertura, etc.).")

    # Variáveis Numéricas
    condominio: float = Field(
        ge=0, le=5000, description="Valor mensal do condomínio em R$ (0 a 5000)."
    )
    area_m2: float = Field(
        ge=20,
        le=1000,
        description="Área útil do imóvel em metros quadrados (20 a 1000 m²).",
    )
    quartos: int = Field(
        ge=0, le=8, description="Quantidade de quartos no imóvel (0 a 8)."
    )
    banheiros: int = Field(
        ge=0, le=8, description="Quantidade de banheiros no imóvel (0 a 8)."
    )
    vagas: int = Field(
        ge=0, le=8, description="Quantidade de vagas de garagem no imóvel (0 a 8)."
    )

    # Variáveis Booleanas (Opcionais)
    piscina: bool = Field(default=False, description="Indica presença de piscina.")
    espaco_gourmet: bool = Field(
        default=False, description="Indica presença de espaço gourmet ou churrasqueira."
    )
    academia: bool = Field(default=False, description="Indica presença de academia.")
    spa_massagem: bool = Field(
        default=False, description="Indica presença de spa, sauna ou sala de massagem."
    )
    espaco_lazer: bool = Field(
        default=False,
        description="Indica presença de salão de festas ou área de lazer social.",
    )
    area_trabalho: bool = Field(
        default=False, description="Indica presença de coworking ou sala de reuniões."
    )
    espaco_infantil: bool = Field(
        default=False, description="Indica presença de playground ou brinquedoteca."
    )
    area_esportiva: bool = Field(
        default=False, description="Indica presença de quadra ou área esportiva."
    )
    portaria: bool = Field(
        default=False,
        description="Indica presença de portaria, recepção ou condomínio fechado.",
    )
    seguranca: bool = Field(
        default=False,
        description="Indica presença de monitoramento, alarme ou segurança 24h.",
    )
    servicos_garagem: bool = Field(
        default=False,
        description="Indica presença de garagem coberta, vagas extras ou bicicletário.",
    )
    acessibilidade: bool = Field(
        default=False, description="Indica presença de elevador ou acessibilidade PCD."
    )
    pets: bool = Field(
        default=False, description="Indica permissão de animais ou espaço pet."
    )
    varanda: bool = Field(
        default=False, description="Indica presença de varanda, sacada ou deck."
    )
    area_verde: bool = Field(
        default=False, description="Indica presença de jardim, quintal ou área verde."
    )
    espaco_natural: bool = Field(
        default=False,
        description="Indica vista panorâmica ou proximidade de áreas naturais.",
    )
    acabamento_premium: bool = Field(
        default=False,
        description="Indica acabamento diferenciado (porcelanato, blindex, etc.).",
    )
    moveis_embutidos: bool = Field(
        default=False,
        description="Indica presença de móveis planejados, armários ou closet.",
    )
    layout_premium: bool = Field(
        default=False,
        description="Indica lavabo, ambientes integrados ou pé-direito alto.",
    )
    cozinha: bool = Field(
        default=False, description="Indica cozinha americana, copa ou despensa."
    )
    servicos: bool = Field(
        default=False, description="Indica lavanderia, área ou dependência de serviço."
    )
    conforto_interno: bool = Field(
        default=False,
        description="Indica ar-condicionado, ventilação natural ou isolamento acústico.",
    )
    mobiliado: bool = Field(
        default=False, description="Indica se o imóvel é entregue mobiliado."
    )
    casa_inteligente: bool = Field(
        default=False, description="Indica recursos de automação ou fechadura digital."
    )
    servicos_conectividade: bool = Field(
        default=False,
        description="Indica infraestrutura de internet ou cabeamento estruturado.",
    )
    infra_energetica: bool = Field(
        default=False,
        description="Indica energia solar, gerador ou carregador elétrico.",
    )
    infra_hidrica: bool = Field(
        default=False, description="Indica reservatório próprio ou poço artesiano."
    )
    servicos_sustentaveis: bool = Field(
        default=False,
        description="Indica coleta seletiva ou práticas sustentáveis no condomínio.",
    )

    # Variáveis Geográficas (resolvidas pelo frontend antes do envio)
    latitude: float | None = Field(
        default=None,
        ge=MIN_LATITUDE,
        le=MAX_LATITUDE,
        description="Latitude do imóvel dentro dos limites geográficos de Goiânia (-16.85 a -16.55).",
    )
    longitude: float | None = Field(
        default=None,
        ge=MIN_LONGITUDE,
        le=MAX_LONGITUDE,
        description="Longitude do imóvel dentro dos limites geográficos de Goiânia (-49.45 a -49.15).",
    )

    @field_validator("latitude", "longitude", mode="before")
    @classmethod
    def _normalize_nan_coordinates(cls, value: float | None) -> float | None:
        """Converte valores ``NaN`` recebidos internamente para ``None``."""
        if isinstance(value, float) and math.isnan(value):
            return None
        return value

    @model_validator(mode="after")
    def _validate_coordinate_pair(self) -> Self:
        """Exige que latitude e longitude sejam informadas em conjunto ou ambas omitidas."""
        has_lat = self.latitude is not None
        has_lon = self.longitude is not None
        if has_lat != has_lon:
            raise ValueError(
                "Latitude e longitude devem ser informadas em conjunto ou ambas omitidas."
            )
        return self


class PredictionResponse(BaseModel):
    """Schema de resposta com a estimativa de preço calculada pelo modelo."""

    estimated_price: float = Field(
        ...,
        description="Valor estimado de venda do imóvel pelo modelo de Machine Learning.",
        examples=[1250000.0],
    )
    currency: str = Field(
        default="BRL",
        description="Código da moeda do valor estimado (padrão: Real Brasileiro).",
        examples=["BRL"],
    )


class HealthResponse(BaseModel):
    """Schema de resposta para checagem de saúde da API e status do modelo."""

    status: str = Field(
        default="healthy",
        description="Status operacional da aplicação ('healthy' ou 'degraded').",
    )
    model_loaded: bool = Field(
        ..., description="Indica se o modelo de ML está carregado na memória."
    )
