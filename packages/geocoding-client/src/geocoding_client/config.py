"""Módulo de configuração do pacote geocoding-client.

Este módulo utiliza Pydantic Settings para carregar e validar as variáveis de ambiente
da aplicação cliente, tais como a URL base da API e a chave de autenticação M2M.
"""

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ClientSettings(BaseSettings):
    """Gerencia as configurações de ambiente do cliente de Geocodificação.

    Attributes:
        geo_api_url (str): URL base da API interna (Variável: ``GEO_API_URL``).
        geo_api_key (str): Chave M2M enviada no cabeçalho X-API-Key (Variável: ``GEO_API_KEY``).
        timeout (float): Tempo limite padrão para requisições HTTP em segundos
            (Variáveis aceitas: ``GEO_TIMEOUT`` ou ``TIMEOUT``).
        max_retries (int): Número máximo de tentativas do Exponential Backoff
            (Variáveis aceitas: ``GEO_MAX_RETRIES`` ou ``MAX_RETRIES``).
        backoff_factor (float): Fator multiplicador do atraso exponencial
            (Variáveis aceitas: ``GEO_BACKOFF_FACTOR`` ou ``BACKOFF_FACTOR``).
    """

    geo_api_url: str = Field(
        default="http://localhost:8002",
        description="URL base da API interna de Geocodificação (ex: GEO_API_URL)",
    )

    geo_api_key: str = Field(
        default="geocoding_secret_key_change_me",
        description="Chave de autenticação M2M enviada via X-API-Key (ex: GEO_API_KEY)",
    )

    timeout: float = Field(
        default=15.0,
        validation_alias=AliasChoices("GEO_TIMEOUT", "TIMEOUT", "timeout"),
        description="Timeout padrão das requisições em segundos",
    )

    max_retries: int = Field(
        default=5,
        validation_alias=AliasChoices("GEO_MAX_RETRIES", "MAX_RETRIES", "max_retries"),
        description="Número máximo de tentativas no exponential backoff em 429/5xx",
    )

    backoff_factor: float = Field(
        default=2.0,
        validation_alias=AliasChoices(
            "GEO_BACKOFF_FACTOR", "BACKOFF_FACTOR", "backoff_factor"
        ),
        description="Fator multiplicador do intervalo de backoff exponencial em segundos",
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )


settings = ClientSettings()
