from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from auth.providers.base import TokenSet


STORE_SCHEMA_VERSION = 1


class AuthStoreError(RuntimeError):
    """Raised when the local auth store cannot be read or written safely."""


class AuthStore:
    def __init__(
        self,
        store_path: Optional[str] = None,
        genesis_home: Optional[str] = None,
    ):
        home_root = genesis_home or os.getenv("GENESIS_HOME")
        if home_root:
            base_dir = os.path.abspath(os.path.expanduser(home_root))
        else:
            base_dir = os.path.join(os.path.expanduser("~"), ".genesis")

        self.base_dir = base_dir
        self.credentials_dir = os.path.join(self.base_dir, "credentials")
        self.store_path = store_path or os.path.join(self.credentials_dir, "auth-store.json")

    def _default_payload(self) -> Dict[str, Any]:
        return {
            "schema_version": STORE_SCHEMA_VERSION,
            "updated_at": self._utc_iso(),
            "profiles": {},
        }

    def _utc_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def _ensure_parent_dir(self):
        os.makedirs(os.path.dirname(self.store_path), exist_ok=True)
        try:
            os.chmod(os.path.dirname(self.store_path), 0o700)
        except OSError:
            # Best-effort; file permission enforcement is the stronger requirement.
            pass

    def load(self) -> Dict[str, Any]:
        if not os.path.exists(self.store_path):
            return self._default_payload()

        try:
            with open(self.store_path, "r", encoding="utf-8") as file_obj:
                payload = json.load(file_obj)
        except FileNotFoundError:
            return self._default_payload()
        except (OSError, json.JSONDecodeError) as error:
            raise AuthStoreError(f"Failed to read auth store: {error}") from error

        if not isinstance(payload, dict):
            raise AuthStoreError("Auth store is corrupted: root payload must be an object.")

        schema_version = payload.get("schema_version")
        if schema_version != STORE_SCHEMA_VERSION:
            raise AuthStoreError(
                f"Unsupported auth store schema version: {schema_version!r}. "
                f"Expected {STORE_SCHEMA_VERSION}."
            )

        profiles = payload.get("profiles")
        if not isinstance(profiles, dict):
            payload["profiles"] = {}

        return payload

    def save(self, payload: Dict[str, Any]):
        if not isinstance(payload, dict):
            raise AuthStoreError("Auth store payload must be a dictionary.")

        payload = dict(payload)
        payload["schema_version"] = STORE_SCHEMA_VERSION
        payload["updated_at"] = self._utc_iso()
        if not isinstance(payload.get("profiles"), dict):
            payload["profiles"] = {}

        self._ensure_parent_dir()
        directory = os.path.dirname(self.store_path)

        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=directory,
                delete=False,
            ) as tmp:
                json.dump(payload, tmp, indent=2, sort_keys=True)
                tmp.flush()
                os.fsync(tmp.fileno())
                temp_path = tmp.name

            os.replace(temp_path, self.store_path)
            os.chmod(self.store_path, 0o600)
        except OSError as error:
            raise AuthStoreError(f"Failed to write auth store: {error}") from error

    def get_profile(self, profile_name: str) -> Optional[Dict[str, Any]]:
        payload = self.load()
        profiles = payload.get("profiles", {})
        profile = profiles.get(profile_name)
        if isinstance(profile, dict):
            return profile
        return None

    def upsert_oauth_profile(
        self,
        *,
        profile_name: str,
        provider_name: str,
        provider_config: Dict[str, Any],
        tokens: TokenSet,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        payload = self.load()
        profiles = payload.setdefault("profiles", {})
        profile_payload: Dict[str, Any] = {
            "profile_name": profile_name,
            "provider": provider_name,
            "auth_type": "oauth",
            "provider_config": dict(provider_config),
            "tokens": tokens.to_store_dict(),
            "updated_at": self._utc_iso(),
        }
        if metadata:
            profile_payload["metadata"] = dict(metadata)
        profiles[profile_name] = profile_payload
        self.save(payload)

    def update_profile_tokens(self, profile_name: str, tokens: TokenSet):
        payload = self.load()
        profiles = payload.setdefault("profiles", {})
        current = profiles.get(profile_name)
        if not isinstance(current, dict):
            raise AuthStoreError(f"OAuth profile not found: {profile_name}")

        current["tokens"] = tokens.to_store_dict()
        current["updated_at"] = self._utc_iso()
        self.save(payload)

