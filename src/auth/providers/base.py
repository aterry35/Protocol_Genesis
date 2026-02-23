from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional


class ProviderConfigError(ValueError):
    """Raised when a provider is missing required configuration."""


class TokenExchangeError(RuntimeError):
    """Raised when a token exchange or refresh fails."""


@dataclass(frozen=True)
class TokenSet:
    access_token: str
    refresh_token: Optional[str] = None
    expires_at: Optional[int] = None  # unix epoch seconds
    token_type: str = "Bearer"
    scope: Optional[str] = None
    raw: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_token_response(cls, payload: Dict[str, Any]) -> "TokenSet":
        access_token = payload.get("access_token")
        if not isinstance(access_token, str) or not access_token.strip():
            raise TokenExchangeError("Token response did not include a valid access_token.")

        refresh_token = payload.get("refresh_token")
        if refresh_token is not None and not isinstance(refresh_token, str):
            refresh_token = None

        expires_at = _parse_expires_at(payload)
        token_type = str(payload.get("token_type") or "Bearer")
        scope = payload.get("scope")
        if scope is not None and not isinstance(scope, str):
            scope = None

        return cls(
            access_token=access_token.strip(),
            refresh_token=refresh_token.strip() if isinstance(refresh_token, str) else None,
            expires_at=expires_at,
            token_type=token_type,
            scope=scope,
            raw=dict(payload),
        )

    def to_store_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "access_token": self.access_token,
            "token_type": self.token_type,
        }
        if self.refresh_token:
            data["refresh_token"] = self.refresh_token
        if self.expires_at is not None:
            data["expires_at"] = self.expires_at
        if self.scope:
            data["scope"] = self.scope
        return data


def _parse_expires_at(payload: Dict[str, Any]) -> Optional[int]:
    expires_at = payload.get("expires_at")
    if isinstance(expires_at, (int, float)):
        return int(expires_at)
    if isinstance(expires_at, str) and expires_at.isdigit():
        return int(expires_at)

    expires_in = payload.get("expires_in")
    if isinstance(expires_in, (int, float)):
        delta = int(expires_in)
    elif isinstance(expires_in, str) and expires_in.isdigit():
        delta = int(expires_in)
    else:
        return None

    dt = datetime.now(timezone.utc) + timedelta(seconds=delta)
    return int(dt.timestamp())


class OAuthProvider(ABC):
    name: str

    @abstractmethod
    def build_authorize_url(
        self,
        state: str,
        code_challenge: str,
        redirect_uri: str,
        scopes: Optional[list[str]] = None,
    ) -> str:
        raise NotImplementedError

    @abstractmethod
    def exchange_code_for_tokens(
        self,
        code: str,
        code_verifier: str,
        redirect_uri: str,
    ) -> TokenSet:
        raise NotImplementedError

    @abstractmethod
    def refresh(self, refresh_token: str) -> TokenSet:
        raise NotImplementedError

