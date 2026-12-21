#!/usr/bin/env bash
# ------------------------------------------------------------------------------
# Script: setup.sh
# Objetivo: Baixar, recortar e preparar o mapa local do Nominatim para Goiânia.
# Uso: ./scripts/setup.sh
# Dependências externas: wget, osmium (osmium-tool).
# ------------------------------------------------------------------------------

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

ARTIFACTS_DIR="$PROJECT_ROOT/artifacts"
NOMINATIM_DIR="$ARTIFACTS_DIR/nominatim"
OPEN_STREET_MAP_DIR="$ARTIFACTS_DIR/open_street_map"

PBF_URL="https://download.geofabrik.de/south-america/brazil/centro-oeste-latest.osm.pbf"
BBOX="-49.45,-16.85,-49.10,-16.55"

source "$SCRIPT_DIR/utils.sh"

# Verifica se um binário obrigatório está disponível no PATH.
#
# Globals:
#   None
# Arguments:
#   $1 (string) - Nome do comando obrigatório.
# Returns:
#   0 se encontrado; encerra o script com código 1 caso ausente.
require_command() {
    local cmd="$1"
    if ! command -v "$cmd" >/dev/null 2>&1; then
        log_error "Dependência obrigatória não encontrada no PATH: '$cmd'."
        exit 1
    fi
}

# ------------------------------------------------------------------------------

log_info "Iniciando configuração do Geocoder."

require_command "wget"
require_command "osmium"

log_info "[1/3] Configurando estrutura de diretórios."
mkdir -p "$ARTIFACTS_DIR"
mkdir -p "$NOMINATIM_DIR"
mkdir -p "$OPEN_STREET_MAP_DIR"
log_info "Artefatos salvos em: $ARTIFACTS_DIR."

log_info "[2/3] Download do mapa do Centro-Oeste (OSM)."

OSM_FILE="$OPEN_STREET_MAP_DIR/centro-oeste-latest.osm.pbf"
if [ ! -s "$OSM_FILE" ]; then
    log_info "Baixando dados do Centro-Oeste."
    TMP_OSM_FILE="${OSM_FILE}.tmp"
    rm -f "$TMP_OSM_FILE"
    wget -O "$TMP_OSM_FILE" "$PBF_URL"
    mv "$TMP_OSM_FILE" "$OSM_FILE"
else
    log_info "Dados do Centro-Oeste já encontrados em cache. Pulando download."
fi

log_info "[3/3] Clipagem de Goiânia no mapa do Centro-Oeste (OSM)."

GOIANIA_FILE="$NOMINATIM_DIR/goiania.osm.pbf"
if [ ! -s "$GOIANIA_FILE" ]; then
    log_info "Recortando o mapa para o perímetro de Goiânia."
    TMP_GOIANIA_FILE="${GOIANIA_FILE}.tmp"
    rm -f "$TMP_GOIANIA_FILE"
    osmium extract -b "$BBOX" "$OSM_FILE" -o "$TMP_GOIANIA_FILE"
    mv "$TMP_GOIANIA_FILE" "$GOIANIA_FILE"
else
    log_info "Recorte de Goiânia já encontrado em cache."
fi

log_success "Setup concluído."