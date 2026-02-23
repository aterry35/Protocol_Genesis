from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Dict, List, Optional
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

from .base import OAuthProvider, ProviderConfigError, TokenExchangeError, TokenSet


@dataclass(frozen=True)
class OpenAICodexOAuthConfig:
    authorization_url: str
    token_url: str
    client_id: str
    scopes: List[str]
    redirect_uri: str
    client_secret: Optional[str] = None


class OpenAICodexOAuthProvider(OAuthProvider):
    """
    OAuth provider wrapper for an OpenAI/Codex-style flow.

    TODO: Confirm exact production endpoints/required params. This implementation keeps
    endpoints and client details configurable via environment variables and/or persisted
    profile config so the flow is wired end-to-end without hardcoding uncertain values.
    """

    name = "openai-codex"

    ENV_AUTHORIZATION_URL = "GENESIS_OPENAI_CODEX_AUTHORIZATION_URL"
    ENV_TOKEN_URL = "GENESIS_OPENAI_CODEX_TOKEN_URL"
    ENV_CLIENT_ID = "GENESIS_OPENAI_CODEX_CLIENT_ID"
    ENV_CLIENT_SECRET = "GENESIS_OPENAI_CODEX_CLIENT_SECRET"
    ENV_SCOPES = "GENESIS_OPENAI_CODEX_SCOPES"
    ENV_REDIRECT_URI = "GENESIS_OPENAI_CODEX_REDIRECT_URI"

    DEFAULT_SCOPES = ["openid", "profile", "offline_access"]
    DEFAULT_REDIRECT_URI = "http://localhost:8765/callback"

    def __init__(self, config: OpenAICodexOAuthConfig):
        self.config = config

    @classmethod
    def from_env(cls) -> "OpenAICodexOAuthProvider":
        authorization_url = os.getenv(cls.ENV_AUTHORIZATION_URL, "").strip()
        token_url = os.getenv(cls.ENV_TOKEN_URL, "").strip()
        client_id = os.getenv(cls.ENV_CLIENT_ID, "").strip()
        client_secret = os.getenv(cls.ENV_CLIENT_SECRET, "").strip() or None
        redirect_uri = (
            os.getenv(cls.ENV_REDIRECT_URI, "").strip() or cls.DEFAULT_REDIRECT_URI
        )
        scopes_raw = os.getenv(cls.ENV_SCOPES, "").strip()
        scopes = [s for s in scopes_raw.split() if s] or list(cls.DEFAULT_SCOPES)

        missing = []
        if not authorization_url:
            missing.append(cls.ENV_AUTHORIZATION_URL)
        if not token_url:
            missing.append(cls.ENV_TOKEN_URL)
        if not client_id:
            missing.append(cls.ENV_CLIENT_ID)
        if missing:
            raise ProviderConfigError(
                "Missing OAuth provider configuration: "
                + ", ".join(missing)
                + ". Configure these env vars before running `genesis configure`."
            )

        return cls(
            OpenAICodexOAuthConfig(
                authorization_url=authorization_url,
                token_url=token_url,
                client_id=client_id,
                client_secret=client_secret,
                scopes=scopes,
                redirect_uri=redirect_uri,
            )
        )

    @classmethod
    def from_store_config(cls, provider_config: Dict[str, object]) -> "OpenAICodexOAuthProvider":
        auth_url = str(provider_config.get("authorization_url") or "").strip()
        token_url = str(provider_config.get("token_url") or "").strip()
        client_id = str(provider_config.get("client_id") or "").strip()
        redirect_uri = str(provider_config.get("redirect_uri") or "").strip() or cls.DEFAULT_REDIRECT_URI
        client_secret = provider_config.get("client_secret")
        if client_secret is not None:
            client_secret = str(client_secret).strip() or None
        scopes_obj = provider_config.get("scopes")
        scopes: List[str]
        if isinstance(scopes_obj, list):
            scopes = [str(item).strip() for item in scopes_obj if str(item).strip()]
        else:
            scopes = list(cls.DEFAULT_SCOPES)

        if not auth_url or not token_url or not client_id:
            raise ProviderConfigError("Stored OAuth profile is missing provider endpoint configuration.")

        return cls(
            OpenAICodexOAuthConfig(
                authorization_url=auth_url,
                token_url=token_url,
                client_id=client_id,
                client_secret=client_secret,
                scopes=scopes or list(cls.DEFAULT_SCOPES),
                redirect_uri=redirect_uri,
            )
        )

    def to_store_config(self) -> Dict[str, object]:
        config: Dict[str, object] = {
            "authorization_url": self.config.authorization_url,
            "token_url": self.config.token_url,
            "client_id": self.config.client_id,
            "redirect_uri": self.config.redirect_uri,
            "scopes": list(self.config.scopes),
        }
        if self.config.client_secret:
            # Optional; many PKCE public clients should not need this.
            config["client_secret"] = self.config.client_secret
        return config

    @property
    def redirect_uri(self) -> str:
        return self.config.redirect_uri

    @property
    def scopes(self) -> List[str]:
        return list(self.config.scopes)

    def build_authorize_url(
        self,
        state: str,
        code_challenge: str,
        redirect_uri: str,
        scopes: Optional[list[str]] = None,
    ) -> str:
        if not state:
            raise ValueError("state is required.")
        if not code_challenge:
            raise ValueError("code_challenge is required.")

        params = {
            "response_type": "code",
            "client_id": self.config.client_id,
            "redirect_uri": redirect_uri,
            "scope": " ".join(scopes or self.config.scopes),
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        return f"{self.config.authorization_url}?{urllib_parse.urlencode(params)}"

    def exchange_code_for_tokens(
        self,
        code: str,
        code_verifier: str,
        redirect_uri: str,
    ) -> TokenSet:
        if not code:
            raise ValueError("Authorization code is required.")
        if not code_verifier:
            raise ValueError("code_verifier is required.")

        body = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": self.config.client_id,
            "code_verifier": code_verifier,
        }
        if self.config.client_secret:
            body["client_secret"] = self.config.client_secret

        payload = self._post_token_request(body)
        return TokenSet.from_token_response(payload)

    def refresh(self, refresh_token: str) -> TokenSet:
        if not refresh_token:
            raise ValueError("refresh_token is required.")

        body = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": self.config.client_id,
        }
        if self.config.client_secret:
            body["client_secret"] = self.config.client_secret

        payload = self._post_token_request(body)
        return TokenSet.from_token_response(payload)

    def _post_token_request(self, form: Dict[str, str]) -> Dict[str, object]:
        data = urllib_parse.urlencode(form).encode("utf-8")
        request = urllib_request.Request(
            self.config.token_url,
            data=data,
            method="POST",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
        )
        try:
            with urllib_request.urlopen(request, timeout=30) as response:
                raw = response.read().decode("utf-8")
        except urllib_error.HTTPError as error:
            detail = ""
            try:
                raw_error = error.read().decode("utf-8", errors="replace")
                parsed = json.loads(raw_error)
                detail = str(parsed.get("error_description") or parsed.get("error") or "")
            except Exception:
                detail = ""
            message = f"Token endpoint returned HTTP {error.code}"
            if detail:
                message = f"{message}: {detail}"
            raise TokenExchangeError(message) from error
        except urllib_error.URLError as error:
            raise TokenExchangeError(f"Network error during token exchange: {error.reason}") from error
        except OSError as error:
            raise TokenExchangeError(f"I/O error during token exchange: {error}") from error

        try:
            parsed_payload = json.loads(raw)
        except json.JSONDecodeError as error:
            raise TokenExchangeError("Token endpoint returned invalid JSON.") from error

        if not isinstance(parsed_payload, dict):
            raise TokenExchangeError("Token endpoint response was not a JSON object.")
        return parsed_payload

