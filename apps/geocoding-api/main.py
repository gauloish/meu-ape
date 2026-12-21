"""Ponto de entrada para execução local da Geocoding API via Uvicorn."""

import uvicorn

from src.config import settings


def main() -> None:
    """Inicializa o servidor ASGI Uvicorn para a Geocoding API."""
    uvicorn.run(
        "src.main:app",
        host="0.0.0.0",
        port=settings.api_port,
    )


if __name__ == "__main__":
    main()
