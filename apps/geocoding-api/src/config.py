"""Módulo de configurações e variáveis de ambiente da Geocoding API."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    """Configurações da API de Geocodificação carregadas via variáveis de ambiente.

    Attributes:
        postgres_user (str): Usuário do banco PostgreSQL de cache.
        postgres_password (str): Senha do banco PostgreSQL de cache.
        postgres_host (str): Host do banco PostgreSQL.
        postgres_port (int): Porta TCP do PostgreSQL.
        postgres_db (str): Nome da base de dados de cache.
        db_pool_size (int): Tamanho base do pool de conexões assíncronas.
        db_max_overflow (int): Conexões excedentes permitidas além do pool.
        db_pool_recycle (int): Tempo de reciclagem de conexões em segundos.
        nominatim_url (str): URL interna do servidor Nominatim local.
        user_agent (str): Cabeçalho User-Agent enviado ao Nominatim.
        api_port (int): Porta HTTP da aplicação FastAPI.
        log_level (str): Nível mínimo de log (DEBUG, INFO, WARNING, ERROR).
        geo_api_key_app (str): Chave M2M do perfil comum (app).
        geo_api_key_ml (str): Chave M2M do perfil de alta vazão (ml).
        rate_limit_app_default (str): Limite unitário do perfil app.
        rate_limit_app_batch (str): Limite em lote do perfil app.
        rate_limit_ml_default (str): Limite unitário do perfil ml.
        rate_limit_ml_batch (str): Limite em lote do perfil ml.
    """

    postgres_user: str = "user"
    postgres_password: str = "password"
    postgres_host: str = "cache_db"
    postgres_port: int = 5432
    postgres_db: str = "geocoding_database"

    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_recycle: int = 1800

    nominatim_url: str = "http://nominatim_server:8080"
    user_agent: str = "GeocodingAPI/1.0"

    api_port: int = 8002
    log_level: str = "INFO"

    geo_api_key_app: str = Field(
        default="geocoding_secret_key_change_me",
        description="Chave para consumo comum (Backend)",
    )
    geo_api_key_ml: str = Field(
        default="geocoding_ml_secret_key_change_me",
        description="Chave para pipeline de ML",
    )

    rate_limit_app_default: str = Field(
        default="60/minute", description="Limite padrão para consumo comum (unitário)"
    )
    rate_limit_app_batch: str = Field(
        default="10/minute", description="Limite padrão para consumo comum (em lote)"
    )
    rate_limit_ml_default: str = Field(
        default="600/minute", description="Limite padrão para pipeline de ML (unitário)"
    )
    rate_limit_ml_batch: str = Field(
        default="120/minute", description="Limite padrão para pipeline de ML (em lote)"
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    @property
    def database_url(self) -> str:
        """Constrói a URL assíncrona do PostgreSQL escapando credenciais com segurança.

        Returns:
            str: String de conexão ``postgresql+asyncpg://...`` pronta para o SQLAlchemy.
        """
        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password,
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        ).render_as_string(hide_password=False)


settings = Settings()
