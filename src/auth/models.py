from __future__ import annotations

import json
import os
from typing import Callable, List, Optional
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

from auth.broker import AuthBroker, AuthBrokerError


DEFAULT_OPENAI_BASE_URL = "https://api.openai.com"


class ModelsListError(RuntimeError):
    """Raised when model listing fails."""


def extract_model_ids(payload: object) -> List[str]:
    """
    Parse an OpenAI-style models response and return unique model IDs
    in response order.
    """
    if not isinstance(payload, dict):
        return []

    data = payload.get("data")
    if not isinstance(data, list):
        return []

    seen = set()
    model_ids: List[str] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        model_id = item.get("id")
        if not isinstance(model_id, str):
            continue
        cleaned = model_id.strip()
        if not cleaned or cleaned in seen:
            continue
        model_ids.append(cleaned)
        seen.add(cleaned)
    return model_ids


def build_models_endpoint(base_url: Optional[str] = None) -> str:
    root = (base_url or os.getenv("OPENAI_CODEX_BASE_URL") or DEFAULT_OPENAI_BASE_URL).strip()
    if not root:
        root = DEFAULT_OPENAI_BASE_URL
    return root.rstrip("/") + "/v1/models"


def list_models_for_profile(
    profile_name: str,
    *,
    broker: Optional[AuthBroker] = None,
    base_url: Optional[str] = None,
    opener: Optional[Callable[..., object]] = None,
    timeout_seconds: int = 20,
) -> List[str]:
    auth_broker = broker or AuthBroker()
    endpoint = build_models_endpoint(base_url)
    opener_fn = opener or urllib_request.urlopen

    try:
        access_token = auth_broker.get_access_token(profile_name)
    except AuthBrokerError as error:
        raise ModelsListError(f"Failed to obtain OAuth access token for model listing: {error}") from error

    request = urllib_request.Request(
        endpoint,
        method="GET",
        headers={
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
        },
    )

    try:
        with opener_fn(request, timeout=timeout_seconds) as response:
            raw_body = response.read().decode("utf-8")
    except urllib_error.HTTPError as error:
        sanitized_endpoint = _redact_url(endpoint)
        if error.code in {401, 403}:
            raise ModelsListError(
                f"Models endpoint authorization failed (HTTP {error.code}) at {sanitized_endpoint}."
            ) from error
        raise ModelsListError(
            f"Models endpoint request failed (HTTP {error.code}) at {sanitized_endpoint}."
        ) from error
    except urllib_error.URLError as error:
        sanitized_endpoint = _redact_url(endpoint)
        reason = getattr(error, "reason", "network error")
        raise ModelsListError(
            f"Network error while fetching models from {sanitized_endpoint}: {reason}"
        ) from error
    except OSError as error:
        sanitized_endpoint = _redact_url(endpoint)
        raise ModelsListError(
            f"I/O error while fetching models from {sanitized_endpoint}: {error}"
        ) from error

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError as error:
        sanitized_endpoint = _redact_url(endpoint)
        raise ModelsListError(
            f"Models endpoint returned invalid JSON from {sanitized_endpoint}."
        ) from error

    model_ids = extract_model_ids(payload)
    return model_ids


def _redact_url(url: str) -> str:
    """
    Strip query/fragment to avoid printing sensitive URL parameters in errors.
    """
    parsed = urllib_parse.urlsplit(url)
    safe = urllib_parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
    return safe
