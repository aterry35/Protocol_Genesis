#!/usr/bin/env bash
# Source this file to export OAuth provider endpoints and local runtime defaults.
# Usage:
#   source ./scripts/export_openai_codex_oauth_env.sh
# Then run:
#   ./genesis configure
#
# Important:
# - `genesis configure` generates the per-login authorization URL dynamically
#   (it includes PKCE + state). This script exports the AUTHORIZATION ENDPOINT URL
#   and related variables, not the final one-time auth URL.
# - Replace placeholder values before use.

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  echo "Run this with: source ./scripts/export_openai_codex_oauth_env.sh"
  exit 1
fi

# Optional: custom Genesis home (where OAuth tokens are stored)
# export GENESIS_HOME="$HOME/.genesis"

# Local Genesis Gateway base URL used for model listing and runtime client calls.
export OPENAI_CODEX_BASE_URL="${OPENAI_CODEX_BASE_URL:-http://127.0.0.1:8787}"

# OAuth provider endpoints for the local Genesis Gateway (required for `./genesis configure`)
export GENESIS_OPENAI_CODEX_AUTHORIZATION_URL="${GENESIS_OPENAI_CODEX_AUTHORIZATION_URL:-http://127.0.0.1:8787/oauth/authorize}"
export GENESIS_OPENAI_CODEX_TOKEN_URL="${GENESIS_OPENAI_CODEX_TOKEN_URL:-http://127.0.0.1:8787/oauth/token}"

# OAuth client details (must match a client registered in the gateway)
export GENESIS_OPENAI_CODEX_CLIENT_ID="${GENESIS_OPENAI_CODEX_CLIENT_ID:-genesis-cli}"

# Optional: only if your provider requires a client secret in the token exchange.
# For PKCE public clients, leave this unset.
# export GENESIS_OPENAI_CODEX_CLIENT_SECRET="YOUR_CLIENT_SECRET"

# Redirect URI must exactly match what is registered with your OAuth provider.
export GENESIS_OPENAI_CODEX_REDIRECT_URI="${GENESIS_OPENAI_CODEX_REDIRECT_URI:-http://localhost:8765/callback}"

# Space-separated OAuth scopes requested from the gateway.
export GENESIS_OPENAI_CODEX_SCOPES="${GENESIS_OPENAI_CODEX_SCOPES:-openid profile offline_access}"

# Non-secret local runtime defaults (also written by `./genesis configure`)
export LLM_PROVIDER="${LLM_PROVIDER:-openai-codex}"
export LLM_AUTH_PROFILE="${LLM_AUTH_PROFILE:-openai-codex:default}"

# `LLM_MODEL` is selected during `./genesis configure` after model discovery.
# You can pre-set it here if you want to skip changing it later:
# export LLM_MODEL="gpt-5.3-codex"

echo "Gateway OAuth environment variables exported for Genesis."
echo "Ensure the local gateway is running on 127.0.0.1:8787, then run: ./genesis configure"
