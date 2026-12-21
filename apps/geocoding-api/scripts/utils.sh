#!/usr/bin/env bash
# ------------------------------------------------------------------------------
# Script: utils.sh
# Objetivo: Funções utilitárias para padronização de logs com cores em shell.
# Uso: source "$(dirname "${BASH_SOURCE[0]}")/utils.sh"
# ------------------------------------------------------------------------------

readonly COLOR_BOLD='\033[1m'       # Bold
readonly COLOR_INFO='\033[0;36m'    # Ciano
readonly COLOR_SUCCESS='\033[0;32m' # Verde
readonly COLOR_WARN='\033[1;33m'    # Amarelo
readonly COLOR_ERROR='\033[0;31m'   # Vermelho
readonly COLOR_RESET='\033[0m'      # Remove a formatação

# Retorna o carimbo de data/hora atual formatado (YYYY-MM-DD HH:MM:SS).
#
# Globals:
#   None
# Arguments:
#   None
# Outputs:
#   Escreve o timestamp formatado em stdout.
# Returns:
#   0 em caso de sucesso.
_timestamp() {
    date +"%Y-%m-%d %H:%M:%S"
}

# Emite uma mensagem informativa formatada em stdout.
#
# Globals:
#   COLOR_BOLD, COLOR_INFO, COLOR_RESET (string, somente leitura) - Códigos ANSI.
# Arguments:
#   $1 (string) - Mensagem de log.
# Outputs:
#   Escreve a linha de log em stdout.
# Returns:
#   0 em caso de sucesso.
log_info() {
    echo -e "${COLOR_BOLD}[$(_timestamp)]${COLOR_RESET} ${COLOR_INFO}INFO${COLOR_RESET}: $1"
}

# Emite uma mensagem de sucesso formatada em stdout.
#
# Globals:
#   COLOR_BOLD, COLOR_SUCCESS, COLOR_RESET (string, somente leitura) - Códigos ANSI.
# Arguments:
#   $1 (string) - Mensagem de log.
# Outputs:
#   Escreve a linha de log em stdout.
# Returns:
#   0 em caso de sucesso.
log_success() {
    echo -e "${COLOR_BOLD}[$(_timestamp)]${COLOR_RESET} ${COLOR_SUCCESS}SUCCESS${COLOR_RESET}: $1"
}

# Emite uma mensagem de alerta formatada em stdout.
#
# Globals:
#   COLOR_BOLD, COLOR_WARN, COLOR_RESET (string, somente leitura) - Códigos ANSI.
# Arguments:
#   $1 (string) - Mensagem de alerta.
# Outputs:
#   Escreve a linha de log em stdout.
# Returns:
#   0 em caso de sucesso.
log_warn() {
    echo -e "${COLOR_BOLD}[$(_timestamp)]${COLOR_RESET} ${COLOR_WARN}WARN${COLOR_RESET}: $1"
}

# Emite uma mensagem de erro formatada em stderr.
#
# Globals:
#   COLOR_BOLD, COLOR_ERROR, COLOR_RESET (string, somente leitura) - Códigos ANSI.
# Arguments:
#   $1 (string) - Mensagem de erro.
# Outputs:
#   Escreve a linha de log em stderr.
# Returns:
#   0 em caso de sucesso.
log_error() {
    echo -e "${COLOR_BOLD}[$(_timestamp)]${COLOR_RESET} ${COLOR_ERROR}ERROR${COLOR_RESET}: $1" >&2
}