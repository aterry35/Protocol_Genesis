from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from jose import ExpiredSignatureError, JWTError, jwt
from passlib.context import CryptContext

# Passlib 1.7.x expects bcrypt.__about__.__version__, but newer bcrypt releases
# expose only __version__. Add a compatibility shim before passlib loads backend details.
try:  # pragma: no cover - environment-specific compatibility
    import bcrypt as _bcrypt  # type: ignore

    if not hasattr(_bcrypt, "__about__") and hasattr(_bcrypt, "__version__"):
        class _BcryptAbout:
            __version__ = _bcrypt.__version__

        _bcrypt.__about__ = _BcryptAbout()  # type: ignore[attr-defined]
except Exception:
    _bcrypt = None

from .config import GatewaySettings


pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return pwd_context.verify(password, password_hash)
    except Exception:
        return False


def new_secret_token() -> str:
    return secrets.token_urlsafe(32)


def hash_stored_token(token: str, signing_secret: str) -> str:
    digest = hmac.new(
        signing_secret.encode("utf-8"),
        token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return digest


def create_access_token(
    *,
    settings: GatewaySettings,
    user_id: int,
    username: str,
    client_id: str,
    scope: str,
) -> tuple[str, int]:
    settings.require_runtime_secrets()
    now = datetime.now(timezone.utc)
    exp = now + timedelta(seconds=settings.access_token_ttl_seconds)
    payload: Dict[str, Any] = {
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "sub": str(user_id),
        "usr": username,
        "client_id": client_id,
        "scope": scope,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "jti": new_secret_token(),
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm="HS256")
    return token, settings.access_token_ttl_seconds


def decode_access_token(token: str, settings: GatewaySettings) -> Dict[str, Any]:
    settings.require_runtime_secrets()
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=["HS256"],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
        )
    except ExpiredSignatureError as error:
        raise ValueError("Access token expired.") from error
    except JWTError as error:
        raise ValueError("Invalid access token.") from error

    if claims.get("type") != "access":
        raise ValueError("Invalid token type.")
    return claims
