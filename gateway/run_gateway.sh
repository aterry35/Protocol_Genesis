#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
VENV_DIR="$SCRIPT_DIR/.venv"
GATEWAY_HOME="${GENESIS_GATEWAY_HOME:-$HOME/.genesis-gateway}"
GATEWAY_ENV_FILE="$GATEWAY_HOME/.env"

if [[ ! -d "$VENV_DIR" ]]; then
  echo "Gateway virtualenv not found. Run ./gateway/install_gateway.sh first."
  exit 1
fi

if [[ ! -f "$GATEWAY_ENV_FILE" ]]; then
  echo "Gateway env file not found at $GATEWAY_ENV_FILE"
  echo "Run ./gateway/install_gateway.sh first."
  exit 1
fi

# shellcheck disable=SC1091
source "$VENV_DIR/bin/activate"

set -a
# shellcheck disable=SC1090
source "$GATEWAY_ENV_FILE"
set +a

HOST="${GATEWAY_HOST:-127.0.0.1}"
PORT="${GATEWAY_PORT:-8787}"

cd "$REPO_ROOT"
exec uvicorn gateway.app:app --host "$HOST" --port "$PORT" --no-access-log

