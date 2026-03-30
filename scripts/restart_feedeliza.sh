#!/usr/bin/env bash
set -euo pipefail

TARGET="hml"
CONFIRM_PRODUCTION=0
REASON=""
SKIP_STATUS=0
SKIP_COLLECTSTATIC=0

usage() {
  cat <<USAGE
Uso:
  bash scripts/restart_feedeliza.sh [--target hml|producao] [--confirm-production] [--reason "texto"] [--skip-status] [--skip-collectstatic]

Regras:
  - Alvo padrao: homologacao (hml).
  - Producao exige confirmacao explicita com --confirm-production.
  - Producao exige justificativa com --reason.
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target)
      TARGET="${2:-}"
      shift 2
      ;;
    --confirm-production)
      CONFIRM_PRODUCTION=1
      shift
      ;;
    --reason)
      REASON="${2:-}"
      shift 2
      ;;
    --skip-status)
      SKIP_STATUS=1
      shift
      ;;
    --skip-collectstatic)
      SKIP_COLLECTSTATIC=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Parametro invalido: $1" >&2
      usage
      exit 1
      ;;
  esac
done

TARGET_KEY="$(printf '%s' "$TARGET" | tr '[:upper:]' '[:lower:]')"
SERVICE=""
ENV_LABEL=""
case "$TARGET_KEY" in
  hml|homolog|homologacao)
    SERVICE="gunicorn-feedeliza-hml.service"
    ENV_LABEL="hml"
    ;;
  prod|producao|production)
    SERVICE="gunicorn-feedeliza.service"
    ENV_LABEL="producao"
    ;;
  *)
    echo "Alvo invalido: $TARGET" >&2
    usage
    exit 1
    ;;
esac

if [[ "$ENV_LABEL" == "producao" ]]; then
  if [[ "$CONFIRM_PRODUCTION" -ne 1 ]]; then
    echo "Bloqueado: producao exige --confirm-production." >&2
    exit 2
  fi
  if [[ -z "$(printf '%s' "$REASON" | tr -d ' ')" ]]; then
    echo "Bloqueado: informe --reason para restart em producao." >&2
    exit 2
  fi
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PYTHON_BIN="$PROJECT_DIR/.venv/bin/python"
BASE_ENV_FILE="/etc/default/feedeliza"
HML_ENV_FILE="/etc/default/feedeliza-hml"

load_runtime_env() {
  set -a
  if [[ -f "$BASE_ENV_FILE" ]]; then
    # shellcheck disable=SC1090
    source "$BASE_ENV_FILE"
  fi
  if [[ "$ENV_LABEL" == "hml" && -f "$HML_ENV_FILE" ]]; then
    # shellcheck disable=SC1090
    source "$HML_ENV_FILE"
  fi
  set +a
}

collectstatic_if_needed() {
  if [[ "$SKIP_COLLECTSTATIC" -eq 1 ]]; then
    echo "==> Collectstatic ignorado (--skip-collectstatic)"
    return
  fi

  echo "==> Executando collectstatic"
  "$PYTHON_BIN" "$PROJECT_DIR/manage.py" collectstatic --noinput
}

restart_and_assert_active() {
  local unit="$1"
  local skip_status="$2"

  echo "==> Reiniciando $unit"
  sudo systemctl restart "$unit"

  local active_status
  active_status="$(sudo systemctl is-active "$unit" || true)"
  if [[ "$active_status" != "active" ]]; then
    echo "Servico nao ficou ativo: $unit" >&2
    sudo systemctl status "$unit" --no-pager -n 50 || true
    exit 3
  fi

  if [[ "$skip_status" -ne 1 ]]; then
    sudo systemctl status "$unit" --no-pager -n 20
  fi
}

load_runtime_env
collectstatic_if_needed
restart_and_assert_active "$SERVICE" "$SKIP_STATUS"

TIMESTAMP_UTC="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
ACTOR="${SUDO_USER:-${USER:-unknown}}"
AUDIT_LOG="$PROJECT_DIR/logs/deploy_audit.log"
mkdir -p "$(dirname "$AUDIT_LOG")"
REASON_SANITIZED="${REASON//$'\n'/ }"
REASON_SANITIZED="${REASON_SANITIZED//\"/\'}"
printf '%s env=%s service=%s actor=%s confirm_production=%s reason="%s"\n' \
  "$TIMESTAMP_UTC" "$ENV_LABEL" "$SERVICE" "$ACTOR" "$CONFIRM_PRODUCTION" "$REASON_SANITIZED" >> "$AUDIT_LOG"

echo "==> Restart concluido em $ENV_LABEL ($SERVICE)"
