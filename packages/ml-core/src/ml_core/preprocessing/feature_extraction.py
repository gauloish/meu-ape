"""Módulo de extração de características (Feature Extraction) de imóveis.

Extrai variáveis booleanas de comodidades (ex: piscina, academia, churrasqueira) a partir da coluna `comodidades`
e refina a classificação do imóvel em `tipo_imovel` a partir dos textos da coluna `titulo`.
"""

import re
from typing import Any

import pandas as pd
from loguru import logger

from ml_core.preprocessing.constants import FEATURES_MAPPING

_TRUTHY_STRINGS: frozenset[str] = frozenset({"true", "1", "sim", "yes", "s", "y"})


def _parse_bool_value(value: Any) -> bool:
    """Converte valores heterogêneos (bool, string, numérico ou nulo) para booleano seguro.

    Args:
        value (Any): Valor bruto originado de CSV, JSON-LD ou banco de dados.

    Returns:
        bool: ``True`` para representações afirmativas; ``False`` caso contrário ou se nulo.
    """
    if value is None or pd.isna(value):
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in _TRUTHY_STRINGS


class FeatureExtractor:
    """Extrai novas variáveis descritivas e estruturadas a partir de campos textuais."""

    def __init__(self) -> None:
        """Inicializa o extrator de características."""

    def _get_amenities_pattern(self, amenities: list[str]) -> str:
        """Gera o padrão Regex seguro contendo as palavras-chave da comodidade, escapando caracteres especiais.

        Args:
            amenities (List[str]): Lista de palavras-chave de comodidades.

        Returns:
            str: Padrão Regex pronto para busca textual (ex: "Piscina|Piscina Aquecida").
        """
        escaped_amenities = [re.escape(a) for a in amenities]

        return "|".join(escaped_amenities)

    def _extract_amenities_feature(
        self, df: pd.DataFrame, amenities: list[str]
    ) -> pd.Series:
        """Extrai uma coluna booleana indicando se o texto da coluna `comodidades` contém alguma palavra-chave.

        Args:
            df (pd.DataFrame): DataFrame contendo a coluna `comodidades`.
            amenities (List[str]): Lista de palavras-chave.

        Returns:
            pd.Series: Serie booleana indicando a presença da comodidade.
        """
        if "comodidades" not in df.columns:
            return pd.Series(False, index=df.index, dtype="boolean")

        pattern = self._get_amenities_pattern(amenities)

        return (
            df["comodidades"]
            .fillna("")
            .astype(str)
            .str.contains(pat=pattern, regex=True, case=False)
            .astype("boolean")
        )

    def _extract_amenities_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """Extrai todas as variáveis de comodidades mapeadas em `FEATURES_MAPPING`.

        Args:
            df (pd.DataFrame): DataFrame de entrada.

        Returns:
            pd.DataFrame: DataFrame atualizado com as novas colunas de comodidade.
        """
        logger.info("Extraindo variáveis de comodidades.")

        df = df.copy()
        for feature_name, amenities in FEATURES_MAPPING.items():
            logger.debug(f"Extraindo comodidade para '{feature_name}'.")

            df[feature_name] = self._extract_amenities_feature(df, amenities)

        if "aceita_pets" in df.columns:
            pets_flag = df["aceita_pets"].map(_parse_bool_value).astype("boolean")
            df["pets"] = df["pets"] | pets_flag

            df = df.drop(columns=["aceita_pets"])

        if "comodidades" in df.columns:
            df = df.drop(columns=["comodidades"])

        return df

    def _extract_real_state_classes(self, df: pd.DataFrame) -> pd.DataFrame:
        """Extrai a categoria do imóvel da coluna `titulo` para preencher valores genéricos ('outro') em `tipo_imovel`.

        Args:
            df (pd.DataFrame): DataFrame de entrada.

        Returns:
            pd.DataFrame: DataFrame com a coluna `tipo_imovel` refinada.
        """
        if "titulo" not in df.columns or "tipo_imovel" not in df.columns:
            return df.drop(columns=["titulo"], errors="ignore")

        logger.info("Extraindo tipo do imóvel a partir da coluna 'titulo'.")

        df = df.copy()
        if df.empty:
            return df.drop(columns=["titulo"], errors="ignore")

        first_word = (
            df["titulo"]
            .fillna("")
            .astype(str)
            .str.strip()
            .str.split()
            .str[0]
            .fillna("")
            .str.lower()
        )

        class_mapping = {
            "casa": "casa",
            "apartamento": "apartamento",
            "flat": "flat",
            "cobertura": "cobertura",
            "sobrado": "sobrado",
            "studio": "studio",
        }

        extracted_classes = first_word.map(class_mapping).fillna("outro")

        mask = df["tipo_imovel"] == "outro"
        df.loc[mask, "tipo_imovel"] = extracted_classes[mask]

        return df.drop(columns=["titulo"], errors="ignore")

    def _convert_dtypes(self, df: pd.DataFrame) -> pd.DataFrame:
        """Converte os dtypes do DataFrame para tipos de dados nativos otimizados.

        Args:
            df (pd.DataFrame): DataFrame de entrada.

        Returns:
            pd.DataFrame: DataFrame com dtypes convertidos.
        """
        return df.reset_index(drop=True).convert_dtypes()

    def __call__(self, df: pd.DataFrame) -> pd.DataFrame:
        """Executa a pipeline de extração de características.

        Args:
            df (pd.DataFrame): DataFrame de entrada.

        Returns:
            pd.DataFrame: DataFrame com as novas características extraídas.
        """
        logger.info("Iniciando etapa de extração de características.")

        df = (
            df.pipe(self._extract_amenities_features)
            .pipe(self._extract_real_state_classes)
            .pipe(self._convert_dtypes)
        )

        logger.info("Etapa de extração de características finalizada com sucesso.")

        return df
