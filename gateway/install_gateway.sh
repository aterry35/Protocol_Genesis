#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
VENV_DIR="$SCRIPT_DIR/.venv"
GATEWAY_HOME="${GENESIS_GATEWAY_HOME:-$HOME/.genesis-gateway}"
GATEWAY_ENV_FILE="$GATEWAY_HOME/.env"

echo "== Genesis Gateway Install =="
echo "Repo root: $REPO_ROOT"
echo "Gateway home: $GATEWAY_HOME"

mkdir -p "$GATEWAY_HOME"

if command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN="python3"
elif command -v python >/dev/null 2>&1; then
  PYTHON_BIN="python"
else
  echo "Python 3 is required."
  exit 1
fi

if [[ ! -d "$VENV_DIR" ]]; then
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

# shellcheck disable=SC1091
source "$VENV_DIR/bin/activate"

python -m pip install --upgrade pip
python -m pip install -r "$SCRIPT_DIR/requirements.txt"

if [[ ! -f "$GATEWAY_ENV_FILE" ]]; then
  cp "$SCRIPT_DIR/.env.example" "$GATEWAY_ENV_FILE"
  GENERATED_SECRET="$("$PYTHON_BIN" - <<'PY'
import secrets
print(secrets.token_urlsafe(48))
PY
)"
  export GENERATED_SECRET GATEWAY_ENV_FILE
  "$PYTHON_BIN" - <<'PY'
import os
from pathlib import Path

path = Path(os.environ["GATEWAY_ENV_FILE"])
secret = os.environ["GENERATED_SECRET"]
text = path.read_text(encoding="utf-8")
lines = text.splitlines()
out = []
secret_set = False
for line in lines:
    if line.startswith("GATEWAY_JWT_SECRET="):
        out.append(f"GATEWAY_JWT_SECRET={secret}")
        secret_set = True
    else:
        out.append(line)
if not secret_set:
    out.append(f"GATEWAY_JWT_SECRET={secret}")
path.write_text("\n".join(out) + "\n", encoding="utf-8")
PY
  unset GENERATED_SECRET
  chmod 600 "$GATEWAY_ENV_FILE" || true
  echo "Created $GATEWAY_ENV_FILE (remember to set OPENAI_API_KEY)."
else
  echo "Using existing gateway env file: $GATEWAY_ENV_FILE"
fi

echo ""
echo "Install complete."
echo "Next:"
echo "  1) Edit $GATEWAY_ENV_FILE and set OPENAI_API_KEY"
echo "  2) python -m gateway.manage create-client --client-id genesis-cli --redirect-uri http://localhost:8765/callback"
echo "  3) python -m gateway.manage create-user --username <name> --password <password>"
echo "  4) ./gateway/run_gateway.sh"
