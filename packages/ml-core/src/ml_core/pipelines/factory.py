"""Fábrica para construção de pipelines de Machine Learning com pré-processamento e estimador Regressor (XGBoost)."""

from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, OrdinalEncoder

from ml_core.estimators import Regressor
from ml_core.pipelines.constants import BINS_INFO, PAIRS, POINTS
from ml_core.pipelines.feature_groups import FeatureGroups
from ml_core.transformers import (
    BinsDiscretizer,
    ClusterTransformer,
    GeodesicDistanceTransformer,
    RatioTransformer,
)


def _cast_bool_to_float(X: Any) -> np.ndarray:
    """Converte colunas booleanas (incluindo pd.NA, None e tipos nullable) para float com np.nan.

    Args:
        X (Any): Estrutura de dados contendo valores booleanos.

    Returns:
        np.ndarray: Array numpy com valores convertidos para float64.
    """
    if isinstance(X, pd.DataFrame | pd.Series):
        return X.astype(float).to_numpy()

    return np.asarray(X, dtype=np.float64)


def get_transformers(
    bins_discretizer_enabled: bool = True,
    cluster_enabled: bool = True,
    geodesic_distance_enabled: bool = True,
    ratio_enabled: bool = True,
) -> Pipeline:
    """Constrói o pipeline de engenharia de características composto.

    Args:
        bins_discretizer_enabled (bool): Se True, ativa a discretização por bins. Padrão: True.
        cluster_enabled (bool): Se True, ativa a transformação por clusters. Padrão: True.
        geodesic_distance_enabled (bool): Se True, calcula distâncias geodésicas. Padrão: True.
        ratio_enabled (bool): Se True, calcula razões entre colunas numéricas. Padrão: True.

    Returns:
        Pipeline: Pipeline do scikit-learn contendo os transformadores selecionados.
    """
    steps: list[tuple[str, TransformerMixin]] = []

    # 1. Transformer para Discretizador por Bins
    if bins_discretizer_enabled:
        bin_discretizer = BinsDiscretizer(bins_info=BINS_INFO)
        steps.append(("bins_discretizer", bin_discretizer))

    # 2. Transformer para Clusterizador
    if cluster_enabled:
        cluster_transformer = ClusterTransformer()
        steps.append(("cluster_transformer", cluster_transformer))

    # 3. Transformer para Distâncias Geodésicas
    if geodesic_distance_enabled:
        geodesic_distance_transformer = GeodesicDistanceTransformer(points=POINTS)
        steps.append(("geodesic_distance_transformer", geodesic_distance_transformer))

    # 4. Transformer para Razões entre Features
    if ratio_enabled:
        ratio_transformer = RatioTransformer(pairs=PAIRS)
        steps.append(("ratio_transformer", ratio_transformer))

    return Pipeline(steps=steps)


def get_preprocessor(
    feature_groups: FeatureGroups,
    remainder: str = "drop",
    sparse_threshold: float = 0.0,
) -> ColumnTransformer:
    """Constrói o `ColumnTransformer` com sub-pipelines dedicados para cada tipo de feature.

    Sub-pipelines aplicados:
    - **Numéricas:** `SimpleImputer(strategy='median')`.
    - **Categóricas:** `SimpleImputer(strategy='most_frequent')` + `OneHotEncoder(handle_unknown='ignore')`.
    - **Ordinais:** `SimpleImputer(strategy='most_frequent')` + `OrdinalEncoder(unknown_value=-1)`.
    - **Booleanas:** Conversão para float numérico + `SimpleImputer(strategy='most_frequent')`.

    Args:
        feature_groups (FeatureGroups | None): Agrupamento de features por tipo. Se None, utiliza `get_default_feature_groups()`.
        remainder (str): Ação para colunas não especificadas ('drop' ou 'passthrough'). Padrão: 'drop'.
        sparse_threshold (float): Limiar para saída esparsa no ColumnTransformer. Padrão: 0.0.

    Returns:
        ColumnTransformer: Transformador de colunas configurado.
    """
    transformers: list[tuple[str, Pipeline, list[str]]] = []

    # 1. Pipeline para Features Numéricas
    if feature_groups.numeric_features:
        numeric_pipeline = Pipeline(
            steps=[
                ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
            ]
        )
        transformers.append(
            ("numeric", numeric_pipeline, feature_groups.numeric_features)
        )

    # 2. Pipeline para Features Categóricas
    if feature_groups.categorical_features:
        categorical_pipeline = Pipeline(
            steps=[
                (
                    "imputer",
                    SimpleImputer(strategy="most_frequent", keep_empty_features=True),
                ),
                (
                    "encoder",
                    OneHotEncoder(handle_unknown="ignore", sparse_output=False),
                ),
            ]
        )
        transformers.append(
            ("categorical", categorical_pipeline, feature_groups.categorical_features)
        )

    # 3. Pipeline para Features Ordinais
    if feature_groups.ordinal_features:
        ordinal_pipeline = Pipeline(
            steps=[
                (
                    "imputer",
                    SimpleImputer(strategy="most_frequent", keep_empty_features=True),
                ),
                (
                    "encoder",
                    OrdinalEncoder(
                        handle_unknown="use_encoded_value",
                        unknown_value=-1,
                    ),
                ),
            ]
        )
        transformers.append(
            ("ordinal", ordinal_pipeline, feature_groups.ordinal_features)
        )

    # 4. Pipeline para Features Booleanas
    if feature_groups.boolean_features:
        boolean_pipeline = Pipeline(
            steps=[
                (
                    "cast",
                    FunctionTransformer(
                        _cast_bool_to_float,
                        feature_names_out="one-to-one",
                    ),
                ),
                (
                    "imputer",
                    SimpleImputer(strategy="most_frequent", keep_empty_features=True),
                ),
            ]
        )
        transformers.append(
            ("boolean", boolean_pipeline, feature_groups.boolean_features)
        )

    return ColumnTransformer(
        transformers=transformers,
        remainder=remainder,
        sparse_threshold=sparse_threshold,
    )


def _merge_unique(existing: list[str], additions: list[str]) -> list[str]:
    """Combina duas listas de nomes de colunas preservando a ordem e sem duplicatas.

    Args:
        existing (list[str]): Lista original de nomes de colunas.
        additions (list[str]): Novas colunas geradas pelos transformadores.

    Returns:
        list[str]: Lista unificada sem elementos repetidos.
    """
    return list(dict.fromkeys([*existing, *additions]))


def expand_feature_groups(
    feature_groups: FeatureGroups,
    bins_discretizer_enabled: bool = True,
    cluster_enabled: bool = True,
    geodesic_distance_enabled: bool = True,
    ratio_enabled: bool = True,
) -> FeatureGroups:
    """Expande `FeatureGroups` com as colunas engenheiradas criadas por `get_transformers`.

    Garante que o `ColumnTransformer` (com ``remainder="drop"``) não descarte as features
    geradas dinamicamente na etapa ``transformers`` antes do estimador final.

    Args:
        feature_groups (FeatureGroups): Grupos originais extraídos antes dos transformadores.
        bins_discretizer_enabled (bool, optional): Se True, adiciona colunas ``faixa_*`` como ordinais.
            Padrão é True.
        cluster_enabled (bool, optional): Se True, adiciona ``cluster`` como categórica nominal.
            Padrão é True.
        geodesic_distance_enabled (bool, optional): Se True, adiciona distâncias ``distancia_*_km`` como numéricas.
            Padrão é True.
        ratio_enabled (bool, optional): Se True, adiciona razões ``*_por_*`` como numéricas.
            Padrão é True.

    Returns:
        FeatureGroups: Nova instância contendo tanto as features originais quanto as engenheiradas.
    """
    numeric_additions: list[str] = []
    categorical_additions: list[str] = []
    ordinal_additions: list[str] = []

    if bins_discretizer_enabled:
        ordinal_additions.extend(f"faixa_{col}" for col, _, _ in BINS_INFO)

    if cluster_enabled:
        categorical_additions.append("cluster")

    if geodesic_distance_enabled:
        numeric_additions.extend(f"distancia_{point}_km" for point in POINTS)

    if ratio_enabled:
        numeric_additions.extend(f"{num}_por_{den}" for num, den in PAIRS)

    return FeatureGroups(
        numeric_features=_merge_unique(
            feature_groups.numeric_features, numeric_additions
        ),
        categorical_features=_merge_unique(
            feature_groups.categorical_features, categorical_additions
        ),
        ordinal_features=_merge_unique(
            feature_groups.ordinal_features, ordinal_additions
        ),
        boolean_features=list(feature_groups.boolean_features),
    )


def create_training_pipeline(
    feature_groups: FeatureGroups,
    model: BaseEstimator | None = None,
    remainder: str = "drop",
    bins_discretizer_enabled: bool = True,
    cluster_enabled: bool = True,
    geodesic_distance_enabled: bool = True,
    ratio_enabled: bool = True,
    **model_kwargs: Any,
) -> Pipeline:
    """Cria a pipeline completa de treinamento contendo transformadores, pré-processamento e o estimador Regressor.

    Expande automaticamente ``feature_groups`` com as colunas criadas pelos transformadores
    ativos para que todas alcancem o estimador após o ``ColumnTransformer``.

    Args:
        feature_groups (FeatureGroups): Definição de grupos de colunas de entrada por tipo.
        model (BaseEstimator | None, optional): Instância do estimador a utilizar.
            Se None, instancia um ``Regressor``. Padrão é None.
        remainder (str, optional): Comportamento para colunas extras no preprocessor. Padrão é 'drop'.
        bins_discretizer_enabled (bool, optional): Habilita ``BinsDiscretizer``. Padrão é True.
        cluster_enabled (bool, optional): Habilita ``ClusterTransformer``. Padrão é True.
        geodesic_distance_enabled (bool, optional): Habilita ``GeodesicDistanceTransformer``. Padrão é True.
        ratio_enabled (bool, optional): Habilita ``RatioTransformer``. Padrão é True.
        **model_kwargs (Any): Argumentos adicionais para inicializar o ``Regressor`` caso ``model`` seja None.

    Returns:
        Pipeline: Pipeline de Machine Learning completo e pronto para fit/predict.
    """
    transformers = get_transformers(
        bins_discretizer_enabled=bins_discretizer_enabled,
        cluster_enabled=cluster_enabled,
        geodesic_distance_enabled=geodesic_distance_enabled,
        ratio_enabled=ratio_enabled,
    )
    expanded_groups = expand_feature_groups(
        feature_groups=feature_groups,
        bins_discretizer_enabled=bins_discretizer_enabled,
        cluster_enabled=cluster_enabled,
        geodesic_distance_enabled=geodesic_distance_enabled,
        ratio_enabled=ratio_enabled,
    )
    preprocessor = get_preprocessor(
        feature_groups=expanded_groups,
        remainder=remainder,
    )

    if model is None:
        model = Regressor(**model_kwargs)

    return Pipeline(
        steps=[
            ("transformers", transformers),
            ("preprocessor", preprocessor),
            ("model", model),
        ]
    )
