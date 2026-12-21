"""Módulo de treinamento para produção e publicação de artefatos no Hugging Face Hub."""

import importlib.metadata
import json
import os
import platform
from pathlib import Path
from typing import Any

import joblib
import pandas as pd
from datasets import load_dataset
from dotenv import load_dotenv
from huggingface_hub import HfApi
from loguru import logger
from ml_core.pipelines import (
    create_training_pipeline,
    get_feature_groups,
)
from ml_core.preprocessing.data_preprocessor import DataPreprocessor

from src.evaluation.evaluate import evaluate_pipeline
from src.optimization.optimize import optimize_hyperparameters

load_dotenv()


def _collect_environment_metadata() -> dict[str, str]:
    """Coleta versões das bibliotecas críticas de serialização e inferência.

    Returns:
        dict[str, str]: Mapa de nome do pacote para a versão instalada no ambiente de treino.
    """
    packages = ("ml-core", "scikit-learn", "xgboost", "pandas", "numpy", "joblib")
    metadata: dict[str, str] = {"python": platform.python_version()}
    for pkg in packages:
        try:
            metadata[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            metadata[pkg] = "unknown"
    return metadata


def load_data(
    dataset_source: str | pd.DataFrame,
    token: str | None = None,
) -> pd.DataFrame:
    """Carrega o dataset bruto a partir do Hugging Face Hub, caminho de arquivo ou DataFrame.

    Args:
        dataset_source (str | pd.DataFrame): Nome do dataset HF Hub, caminho local Parquet/CSV ou DataFrame.
        token (str | None, optional): Token do Hugging Face Hub para leitura de datasets privados.
            Padrão é None.

    Returns:
        pd.DataFrame: DataFrame bruto carregado.

    Raises:
        ValueError: Se o tipo de fonte de dados for inválido.
    """
    if isinstance(dataset_source, pd.DataFrame):
        return dataset_source.copy()

    if isinstance(dataset_source, str):
        df: pd.DataFrame

        if dataset_source.endswith(".parquet"):
            logger.info(f"Carregando dataset (Parquet) local: {dataset_source}")
            df = pd.read_parquet(dataset_source)

        elif dataset_source.endswith(".csv"):
            logger.info(f"Carregando dataset (CSV) local: {dataset_source}")
            df = pd.read_csv(dataset_source)

        else:
            logger.info(f"Carregando dataset do Hugging Face Hub: {dataset_source}")
            if token:
                ds = load_dataset(dataset_source, split="train", token=token)
            else:
                ds = load_dataset(dataset_source, split="train")
            df = pd.DataFrame(ds.to_pandas())

        return df

    raise ValueError(f"Fonte de dados inválida: {type(dataset_source)}")  # noqa: RUF100, TRY004


def prepare_data(df_raw: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    """Passa os dados brutos pelo DataPreprocessor e separa X e y (preco).

    Args:
        df_raw (pd.DataFrame): DataFrame bruto.

    Returns:
        tuple[pd.DataFrame, pd.Series]: Tupla contendo (X, y).

    Raises:
        KeyError: Se a coluna alvo 'preco' não for encontrada.
    """
    logger.info("Executando DataPreprocessor sobre o dataset bruto.")

    preprocessor = DataPreprocessor()
    df_processed = preprocessor(df_raw)

    if "preco" not in df_processed.columns:
        raise KeyError(
            "A coluna alvo 'preco' não foi encontrada após o pré-processamento."
        )

    y = df_processed["preco"]
    X = df_processed.drop(columns=["preco"])

    logger.info(
        f"Dados preparados com sucesso: {X.shape[0]} amostras, {X.shape[1]} features."
    )

    return X, y


def train_model(
    dataset_source: str | pd.DataFrame,
    repo_id: str | None = None,
    push_to_hub: bool = False,
    token: str | None = None,
    n_trials: int = 20,
    k_folds: int = 5,
    run_evaluation: bool = True,
    output_dir: str | Path = "artifacts",
    random_state: int | None = 1667,
) -> dict[str, Any]:
    """Orquestra o ciclo completo de treinamento para produção e publicação no Hugging Face Hub.

    Fluxo:
    1. Valida credenciais e ``repo_id`` antecipadamente (fail-fast) quando ``push_to_hub=True``.
    2. Carrega dados brutos e executa ``DataPreprocessor``.
    3. Separa ``X`` e ``y``.
    4. Se ``run_evaluation=True``, roda Validação Cruzada Aninhada (``evaluate.py``) para extrair métricas confiáveis.
    5. Otimiza os hiperparâmetros no dataset total (``optimize.py``).
    6. Treina o pipeline final com 100% dos dados.
    7. Salva ``model.joblib`` e ``metrics.json`` (incluindo metadados de ambiente).
    8. Envia exclusivamente os artefatos gerados para o Hugging Face Hub se ``push_to_hub=True``.

    Args:
        dataset_source (str | pd.DataFrame): Nome do dataset HF Hub, caminho local ou DataFrame bruto.
        repo_id (str | None, optional): Repositório do Hugging Face para envio (ex: 'usuario/meu-ape-model').
            Padrão é None.
        push_to_hub (bool, optional): Se True, publica os artefatos no HF Hub. Padrão é False.
        token (str | None, optional): Token do HF Hub. Se None, lê ``os.getenv("HF_TOKEN")``. Padrão é None.
        n_trials (int, optional): Número de trials do Optuna. Padrão é 20.
        k_folds (int, optional): Número de folds para CV. Padrão é 5.
        run_evaluation (bool, optional): Se True, executa Nested CV para extração de métricas. Padrão é True.
        output_dir (str | Path, optional): Diretório local para salvar os artefatos antes do upload.
            Padrão é ``"artifacts"``.
        random_state (int | None, optional): Semente aleatória. Padrão é 1667.

    Returns:
        dict[str, Any]: Dicionário com metadados do treino, melhores parâmetros e métricas.

    Raises:
        ValueError: Se ``push_to_hub`` for True mas o token ou ``repo_id`` não for informado.
    """
    hf_token = token or os.getenv("HF_TOKEN") or None

    if push_to_hub:
        if not hf_token:
            raise ValueError(
                "O parâmetro 'push_to_hub' é True, mas nenhum token do Hugging Face foi encontrado em 'token' ou na variável de ambiente 'HF_TOKEN'."
            )

        if not repo_id:
            raise ValueError(
                "O parâmetro 'repo_id' deve ser informado para publicar no Hugging Face Hub."
            )

    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    df = load_data(dataset_source, token=hf_token)
    X, y = prepare_data(df)
    feature_groups = get_feature_groups(X)

    evaluation_metrics: dict[str, Any] = {}

    if run_evaluation:
        logger.info("Executando Nested CV para extração de métricas do modelo...")

        evaluation_metrics = evaluate_pipeline(
            X=X,
            y=y,
            k_outer=k_folds,
            k_inner=k_folds,
            n_trials=n_trials,
            random_state=random_state,
            feature_groups=feature_groups,
        )

    logger.info("Otimizando hiperparâmetros no dataset completo...")

    best_params, best_score = optimize_hyperparameters(
        X=X,
        y=y,
        n_trials=n_trials,
        k_folds=k_folds,
        random_state=random_state,
        feature_groups=feature_groups,
    )

    logger.info("Treinando pipeline final com 100% dos dados...")

    pipeline = create_training_pipeline(feature_groups=feature_groups)
    pipeline.set_params(**best_params)
    pipeline.fit(X, y)

    model_file_path = output_path / "model.joblib"
    metrics_file_path = output_path / "metrics.json"

    best_params_jsonable = {
        k: (v if not hasattr(v, "get_params") else v.__class__.__name__)
        for k, v in best_params.items()
    }

    metrics_payload = {
        "best_cv_mae": best_score,
        "best_params": best_params_jsonable,
        "n_samples": len(y),
        "n_features": int(X.shape[1]),
        "environment": _collect_environment_metadata(),
        "evaluation": evaluation_metrics,
    }

    joblib.dump(pipeline, model_file_path)

    with open(metrics_file_path, "w", encoding="utf-8") as f:
        json.dump(metrics_payload, f, indent=2, ensure_ascii=False)

    logger.info(f"Artefatos salvos em: {output_path}")

    if push_to_hub and repo_id and hf_token:
        logger.info(f"Enviando artefatos para o Hugging Face Hub (Repo: {repo_id})...")

        api = HfApi()
        api.create_repo(
            repo_id=repo_id, repo_type="model", exist_ok=True, token=hf_token
        )

        api.upload_folder(
            folder_path=str(output_path),
            repo_id=repo_id,
            repo_type="model",
            token=hf_token,
            allow_patterns=["model.joblib", "metrics.json"],
        )

        logger.info("Upload para o Hugging Face Hub concluído com sucesso!")

    return metrics_payload
