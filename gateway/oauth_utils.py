from __future__ import annotations

import base64
import hashlib
import secrets
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse


def generate_code_verifier(length: int = 64) -> str:
    if length < 43 or length > 128:
        raise ValueError("PKCE verifier length must be between 43 and 128.")
    while True:
        value = secrets.token_urlsafe(length)[:length]
        if len(value) >= 43:
            return value


def build_code_challenge(verifier: str) -> str:
    if not verifier:
        raise ValueError("code_verifier is required.")
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def generate_pkce_pair() -> tuple[str, str]:
    verifier = generate_code_verifier()
    return verifier, build_code_challenge(verifier)


def verify_pkce_s256(code_verifier: str, expected_code_challenge: str) -> bool:
    try:
        return build_code_challenge(code_verifier) == expected_code_challenge
    except Exception:
        return False


@dataclass(frozen=True)
class ParsedRedirectCallback:
    code: str
    state: str


def parse_redirect_callback_url(pasted_url: str, expected_state: str) -> ParsedRedirectCallback:
    if not pasted_url or not pasted_url.strip():
        raise ValueError("No redirect URL provided.")
    parsed = urlparse(pasted_url.strip())
    params = parse_qs(parsed.query, keep_blank_values=False)

    if "error" in params:
        error = params.get("error", ["oauth_error"])[0]
        raise ValueError(f"OAuth provider returned an error: {error}")

    code = _first(params, "code")
    state = _first(params, "state")
    if not code:
        raise ValueError("Redirect URL did not include a code parameter.")
    if not state:
        raise ValueError("Redirect URL did not include a state parameter.")
    if state != expected_state:
        raise ValueError("State mismatch.")
    return ParsedRedirectCallback(code=code, state=state)


def _first(params: dict[str, list[str]], key: str) -> str | None:
    values = params.get(key)
    if not values:
        return None
    value = values[0].strip()
    return value or None

