from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse


@dataclass(frozen=True)
class OAuthCallbackParams:
    code: str
    state: str


def parse_oauth_callback_url(pasted_url: str, expected_state: str) -> OAuthCallbackParams:
    if not pasted_url or not pasted_url.strip():
        raise ValueError("No redirect URL provided.")
    if not expected_state:
        raise ValueError("Expected state is required.")

    parsed = urlparse(pasted_url.strip())
    query_params = parse_qs(parsed.query, keep_blank_values=False)
    fragment_params = parse_qs(parsed.fragment, keep_blank_values=False)

    params = {}
    params.update(fragment_params)
    params.update(query_params)

    if "error" in params:
        error = params.get("error", ["oauth_error"])[0]
        raise ValueError(f"OAuth provider returned an error: {error}")

    code_values = params.get("code")
    state_values = params.get("state")

    if not code_values or not code_values[0]:
        raise ValueError("Redirect URL did not contain an authorization code.")
    if not state_values or not state_values[0]:
        raise ValueError("Redirect URL did not contain a state parameter.")

    state = state_values[0]
    if state != expected_state:
        raise ValueError("State mismatch. Aborting OAuth flow.")

    return OAuthCallbackParams(code=code_values[0], state=state)

