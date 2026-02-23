from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv


DEFAULT_GATEWAY_HOME = Path.home() / ".genesis-gateway"


def get_gateway_home() -> Path:
    override = os.getenv("GENESIS_GATEWAY_HOME")
    if override:
        return Path(override).expanduser().resolve()
    return DEFAULT_GATEWAY_HOME


def get_gateway_env_path() -> Path:
    return get_gateway_home() / ".env"


def ensure_gateway_home_exists() -> Path:
    home = get_gateway_home()
    home.mkdir(parents=True, exist_ok=True)
    return home


def load_gateway_env() -> None:
    ensure_gateway_home_exists()
    load_dotenv(get_gateway_env_path(), override=False)


@dataclass(frozen=True)
class GatewaySettings:
    gateway_home: Path
    db_path: Path
    base_url: str
    host: str
    port: int
    jwt_secret: str
    jwt_issuer: str
    jwt_audience: str
    auth_code_ttl_seconds: int
    access_token_ttl_seconds: int
    refresh_token_ttl_seconds: int
    openai_api_key: Optional[str]
    openai_upstream_base_url: str

    def require_runtime_secrets(self) -> None:
        if not self.jwt_secret or self.jwt_secret.strip() in {"", "CHANGE_ME", "PLACEHOLDER"}:
            raise RuntimeError(
                "Gateway JWT secret is not configured. Set GATEWAY_JWT_SECRET in ~/.genesis-gateway/.env"
            )

    def require_openai_api_key(self) -> None:
        if not self.openai_api_key:
            raise RuntimeError(
                "OPENAI_API_KEY is not configured in ~/.genesis-gateway/.env (gateway-only secret)."
            )


def get_settings() -> GatewaySettings:
    load_gateway_env()
    home = ensure_gateway_home_exists()

    db_path_raw = (os.getenv("GATEWAY_DB_PATH") or "").strip()
    db_path = Path(db_path_raw).expanduser().resolve() if db_path_raw else (home / "gateway.db")

    base_url = (os.getenv("GATEWAY_BASE_URL") or "http://127.0.0.1:8787").strip()
    host = (os.getenv("GATEWAY_HOST") or "127.0.0.1").strip()
    port = _int_env("GATEWAY_PORT", 8787)
    jwt_secret = (os.getenv("GATEWAY_JWT_SECRET") or "").strip()
    issuer = (os.getenv("GATEWAY_ISSUER") or "genesis-gateway").strip()
    audience = (os.getenv("GATEWAY_AUDIENCE") or "genesis-gateway-api").strip()
    auth_code_ttl = _int_env("GATEWAY_AUTH_CODE_TTL_SECONDS", 300)
    access_ttl = _int_env("GATEWAY_ACCESS_TOKEN_TTL_SECONDS", 900)
    refresh_ttl = _int_env("GATEWAY_REFRESH_TOKEN_TTL_SECONDS", 30 * 24 * 60 * 60)
    openai_api_key = (os.getenv("OPENAI_API_KEY") or "").strip() or None
    upstream_base = (os.getenv("OPENAI_UPSTREAM_BASE_URL") or "https://api.openai.com").strip()

    return GatewaySettings(
        gateway_home=home,
        db_path=db_path,
        base_url=base_url.rstrip("/"),
        host=host,
        port=port,
        jwt_secret=jwt_secret,
        jwt_issuer=issuer,
        jwt_audience=audience,
        auth_code_ttl_seconds=auth_code_ttl,
        access_token_ttl_seconds=access_ttl,
        refresh_token_ttl_seconds=refresh_ttl,
        openai_api_key=openai_api_key,
        openai_upstream_base_url=upstream_base.rstrip("/"),
    )


def _int_env(name: str, default: int) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default

