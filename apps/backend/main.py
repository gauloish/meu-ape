"""Ponto de entrada para execução local da API de Inferência via Uvicorn."""

import uvicorn

from src.config import settings


def main() -> None:
    """Inicializa o servidor ASGI Uvicorn para o backend."""
    uvicorn.run(
        "src.main:app",
        host=settings.host,
        port=settings.port,
    )


if __name__ == "__main__":
    main()
