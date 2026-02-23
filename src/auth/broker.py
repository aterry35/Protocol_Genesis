from __future__ import annotations

import time
from typing import Any, Dict, Optional

from auth.providers.base import ProviderConfigError, TokenSet
from auth.providers.openai_codex import OpenAICodexOAuthProvider
from auth.store import AuthStore, AuthStoreError


class AuthBrokerError(RuntimeError):
    """Raised when an OAuth access token cannot be obtained."""


class AuthBroker:
    def __init__(self, store: Optional[AuthStore] = None):
        self.store = store or AuthStore()

    def get_access_token(self, profile_name: str, min_ttl_seconds: int = 60) -> str:
        profile = self.store.get_profile(profile_name)
        if not isinstance(profile, dict):
            raise AuthBrokerError(f"OAuth profile not found: {profile_name}")

        auth_type = str(profile.get("auth_type") or "").strip().lower()
        if auth_type != "oauth":
            raise AuthBrokerError(f"Unsupported auth profile type for {profile_name}: {auth_type}")

        tokens = profile.get("tokens")
        if not isinstance(tokens, dict):
            raise AuthBrokerError(f"OAuth profile {profile_name} is missing token data.")

        access_token = tokens.get("access_token")
        expires_at = _as_optional_int(tokens.get("expires_at"))
        if isinstance(access_token, str) and access_token and not self._is_expiring(expires_at, min_ttl_seconds):
            return access_token

        refresh_token = tokens.get("refresh_token")
        if not isinstance(refresh_token, str) or not refresh_token.strip():
            raise AuthBrokerError(
                f"OAuth profile {profile_name} does not have a refresh token and access token is unavailable/expired."
            )

        provider_name = str(profile.get("provider") or "").strip()
        provider_config = profile.get("provider_config")
        if not isinstance(provider_config, dict):
            raise AuthBrokerError(f"OAuth profile {profile_name} is missing provider configuration.")

        provider = self._build_provider(provider_name, provider_config)
        try:
            refreshed = provider.refresh(refresh_token.strip())
        except (AuthStoreError, ProviderConfigError, Exception) as error:
            raise AuthBrokerError(f"Failed to refresh OAuth token for profile {profile_name}: {error}") from error

        # Some providers omit refresh_token on refresh responses.
        if not refreshed.refresh_token:
            refreshed = TokenSet(
                access_token=refreshed.access_token,
                refresh_token=refresh_token.strip(),
                expires_at=refreshed.expires_at,
                token_type=refreshed.token_type,
                scope=refreshed.scope,
                raw=refreshed.raw,
            )

        self.store.update_profile_tokens(profile_name, refreshed)
        return refreshed.access_token

    def _build_provider(self, provider_name: str, provider_config: Dict[str, Any]):
        if provider_name == OpenAICodexOAuthProvider.name:
            return OpenAICodexOAuthProvider.from_store_config(provider_config)
        raise AuthBrokerError(f"Unsupported OAuth provider in auth store: {provider_name}")

    @staticmethod
    def _is_expiring(expires_at: Optional[int], min_ttl_seconds: int) -> bool:
        if expires_at is None:
            return False
        return expires_at <= int(time.time()) + max(0, min_ttl_seconds)


def _as_optional_int(value: object) -> Optional[int]:
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None

