"""Roteador para inferência de preços de imóveis via modelo de Machine Learning."""

import math
from typing import Annotated, Any

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Request, status
from loguru import logger

from src.dependencies import get_model
from src.rate_limiter import get_predict_rate_limit, limiter
from src.schemas import InferenceRequest, PredictionResponse

router = APIRouter(tags=["Predição"])


def request_to_dataframe(payload: InferenceRequest) -> pd.DataFrame:
    """Converte o schema Pydantic da requisição em um ``pandas.DataFrame`` compatível com o pipeline.

    Coordenadas ausentes (``None``) são convertidas explicitamente para ``np.nan`` para
    acionar a imputação configurada nos transformadores do ``ml-core``.

    Args:
        payload (InferenceRequest): Payload validado da requisição de inferência.

    Returns:
        pd.DataFrame: DataFrame de uma linha com as 36 colunas de entrada do modelo.
    """
    data_dict = payload.model_dump()
    if data_dict["latitude"] is None:
        data_dict["latitude"] = np.nan
    if data_dict["longitude"] is None:
        data_dict["longitude"] = np.nan

    return pd.DataFrame([data_dict])


@router.post(
    "/predict",
    response_model=PredictionResponse,
    status_code=status.HTTP_200_OK,
    summary="Previsão do preço de um imóvel",
)
@limiter.limit(get_predict_rate_limit)
def predict_imovel_price(
    request: Request,
    payload: InferenceRequest,
    model: Annotated[Any, Depends(get_model)],
) -> PredictionResponse:
    """Recebe os dados do imóvel e executa a inferência utilizando o modelo carregado.

    Args:
        request (Request): Requisição HTTP FastAPI (utilizada pelo rate limiter).
        payload (InferenceRequest): Características validadas do imóvel.
        model (Any): Pipeline scikit-learn/XGBoost injetado a partir do estado da aplicação.

    Returns:
        PredictionResponse: Preço estimado em Reais (BRL) arredondado em duas casas decimais.

    Raises:
        HTTPException: 500 se ocorrer falha interna ou valor predito inválido/não finito.
    """
    try:
        df = request_to_dataframe(payload)
        prediction = model.predict(df)

        if hasattr(prediction, "__getitem__"):
            estimated_price = float(prediction[0])
        else:
            estimated_price = float(prediction)

        if not math.isfinite(estimated_price) or estimated_price <= 0:
            raise ValueError(
                f"Valor predito inválido retornado pelo modelo: {estimated_price}"
            )

        logger.info(f"Inferência concluída com sucesso: R$ {estimated_price:,.2f}")

        return PredictionResponse(
            estimated_price=round(estimated_price, 2),
            currency="BRL",
        )

    except Exception as exc:
        logger.error(f"Erro durante a inferência do modelo: {exc}", exc_info=True)

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha interna ao processar a inferência do modelo.",
        ) from exc
