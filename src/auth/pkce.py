import base64
import hashlib
import secrets
from typing import Tuple


def generate_code_verifier(length: int = 64) -> str:
    """
    Generate a PKCE code verifier using URL-safe characters.

    RFC 7636 requires 43-128 chars.
    """
    if length < 43 or length > 128:
        raise ValueError("PKCE code_verifier length must be between 43 and 128.")

    # token_urlsafe may exceed requested length; trim to the exact length.
    while True:
        candidate = secrets.token_urlsafe(length)
        candidate = candidate[:length]
        if len(candidate) >= 43:
            return candidate


def build_code_challenge(code_verifier: str) -> str:
    if not code_verifier:
        raise ValueError("code_verifier is required.")

    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def generate_pkce_pair(verifier_length: int = 64) -> Tuple[str, str]:
    verifier = generate_code_verifier(verifier_length)
    challenge = build_code_challenge(verifier)
    return verifier, challenge

