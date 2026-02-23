from __future__ import annotations

import html
from datetime import datetime, timedelta
from typing import Dict
from urllib.parse import parse_qs, urlencode

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from .config import GatewaySettings, get_settings
from .db import (
    AuthorizationCode,
    OAuthClient,
    RefreshToken,
    User,
    get_session_factory,
    init_db,
)
from .oauth_utils import verify_pkce_s256
from .security import (
    create_access_token,
    hash_stored_token,
    new_secret_token,
    verify_password,
    decode_access_token,
)


app = FastAPI(title="Genesis Local Gateway")


@app.on_event("startup")
def on_startup() -> None:
    init_db()


@app.get("/healthz")
def healthz() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/login", response_class=HTMLResponse)
async def login_form(request: Request) -> HTMLResponse:
    values = dict(request.query_params)
    return HTMLResponse(_render_login_form(values=values, error_message=None))


@app.post("/login")
async def login_submit(request: Request):
    form_values = await _parse_urlencoded_body(request)

    username = (form_values.get("username") or "").strip()
    password = form_values.get("password") or ""
    oauth_values = {
        key: (form_values.get(key) or "")
        for key in (
            "response_type",
            "client_id",
            "redirect_uri",
            "scope",
            "state",
            "code_challenge",
            "code_challenge_method",
        )
    }

    if not username or not password:
        return HTMLResponse(
            _render_login_form(values=oauth_values, error_message="Username and password are required."),
            status_code=400,
        )

    settings = get_settings()
    settings.require_runtime_secrets()
    session_factory = get_session_factory()
    with session_factory() as db:
        user = db.query(User).filter(User.username == username, User.is_active.is_(True)).first()
        if user is None or not verify_password(password, user.password_hash):
            return HTMLResponse(
                _render_login_form(values=oauth_values, error_message="Invalid username or password."),
                status_code=401,
            )

        client = _validate_authorize_request(db, oauth_values)
        scope = (oauth_values.get("scope") or "").strip()
        code = new_secret_token()
        code_hash = hash_stored_token(code, settings.jwt_secret)
        expires_at = datetime.utcnow() + timedelta(seconds=settings.auth_code_ttl_seconds)

        record = AuthorizationCode(
            code_hash=code_hash,
            client_id=client.client_id,
            user_id=user.id,
            redirect_uri=oauth_values["redirect_uri"],
            scope=scope,
            state=(oauth_values.get("state") or ""),
            code_challenge=oauth_values["code_challenge"],
            code_challenge_method=oauth_values["code_challenge_method"],
            expires_at=expires_at,
        )
        db.add(record)
        db.commit()

    redirect_params = {"code": code}
    if oauth_values.get("state"):
        redirect_params["state"] = oauth_values["state"]
    separator = "&" if "?" in oauth_values["redirect_uri"] else "?"
    target = oauth_values["redirect_uri"] + separator + urlencode(redirect_params)
    return RedirectResponse(url=target, status_code=302)


@app.get("/oauth/authorize")
async def oauth_authorize(request: Request):
    params = dict(request.query_params)
    session_factory = get_session_factory()
    with session_factory() as db:
        _validate_authorize_request(db, params)

    login_query = urlencode(
        {
            "response_type": params.get("response_type", ""),
            "client_id": params.get("client_id", ""),
            "redirect_uri": params.get("redirect_uri", ""),
            "scope": params.get("scope", ""),
            "state": params.get("state", ""),
            "code_challenge": params.get("code_challenge", ""),
            "code_challenge_method": params.get("code_challenge_method", ""),
        }
    )
    return RedirectResponse(url=f"/login?{login_query}", status_code=302)


@app.post("/oauth/token")
async def oauth_token(request: Request):
    form = await _parse_urlencoded_body(request)
    grant_type = (form.get("grant_type") or "").strip()

    if grant_type == "authorization_code":
        return await _token_from_authorization_code(form)
    if grant_type == "refresh_token":
        return await _token_from_refresh_token(form)

    raise HTTPException(status_code=400, detail="Unsupported grant_type.")


@app.get("/v1/models")
async def proxy_models(request: Request):
    _require_gateway_bearer(request)
    settings = get_settings()
    settings.require_openai_api_key()
    return await _proxy_request_to_openai(
        settings=settings,
        method="GET",
        path="/v1/models",
        body=None,
        content_type=None,
    )


@app.post("/v1/responses")
async def proxy_responses(request: Request):
    _require_gateway_bearer(request)
    settings = get_settings()
    settings.require_openai_api_key()
    body = await request.body()
    content_type = request.headers.get("content-type") or "application/json"
    return await _proxy_request_to_openai(
        settings=settings,
        method="POST",
        path="/v1/responses",
        body=body,
        content_type=content_type,
    )


async def _token_from_authorization_code(form: Dict[str, str]) -> JSONResponse:
    code = (form.get("code") or "").strip()
    client_id = (form.get("client_id") or "").strip()
    redirect_uri = (form.get("redirect_uri") or "").strip()
    code_verifier = (form.get("code_verifier") or "").strip()

    if not code or not client_id or not redirect_uri or not code_verifier:
        raise HTTPException(status_code=400, detail="Missing required token exchange parameters.")

    settings = get_settings()
    settings.require_runtime_secrets()
    session_factory = get_session_factory()

    with session_factory() as db:
        client = db.query(OAuthClient).filter(OAuthClient.client_id == client_id).first()
        if client is None:
            raise HTTPException(status_code=400, detail="Unknown client_id.")
        if redirect_uri not in client.redirect_uris():
            raise HTTPException(status_code=400, detail="Invalid redirect_uri.")

        code_hash = hash_stored_token(code, settings.jwt_secret)
        auth_code = db.query(AuthorizationCode).filter(AuthorizationCode.code_hash == code_hash).first()
        if auth_code is None:
            raise HTTPException(status_code=400, detail="Invalid authorization code.")
        if auth_code.client_id != client_id or auth_code.redirect_uri != redirect_uri:
            raise HTTPException(status_code=400, detail="Authorization code client/redirect mismatch.")
        if auth_code.used_at is not None:
            raise HTTPException(status_code=400, detail="Authorization code already used.")
        if auth_code.expires_at < datetime.utcnow():
            raise HTTPException(status_code=400, detail="Authorization code expired.")
        if (auth_code.code_challenge_method or "").upper() != "S256":
            raise HTTPException(status_code=400, detail="Unsupported PKCE code_challenge_method.")
        if not verify_pkce_s256(code_verifier, auth_code.code_challenge):
            raise HTTPException(status_code=400, detail="Invalid PKCE code_verifier.")

        user = db.query(User).filter(User.id == auth_code.user_id, User.is_active.is_(True)).first()
        if user is None:
            raise HTTPException(status_code=400, detail="User not found or inactive.")

        auth_code.used_at = datetime.utcnow()

        access_token, expires_in = create_access_token(
            settings=settings,
            user_id=user.id,
            username=user.username,
            client_id=client_id,
            scope=auth_code.scope or "",
        )

        refresh_token_value = None
        if _scope_contains(auth_code.scope, "offline_access"):
            refresh_token_value = _issue_refresh_token(
                db=db,
                settings=settings,
                client_id=client_id,
                user_id=user.id,
                scope=auth_code.scope or "",
            )

        db.commit()

    payload = {
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": expires_in,
        "scope": auth_code.scope or "",
    }
    if refresh_token_value:
        payload["refresh_token"] = refresh_token_value
    return JSONResponse(payload)


async def _token_from_refresh_token(form: Dict[str, str]) -> JSONResponse:
    refresh_token = (form.get("refresh_token") or "").strip()
    client_id = (form.get("client_id") or "").strip()
    if not refresh_token or not client_id:
        raise HTTPException(status_code=400, detail="Missing refresh_token or client_id.")

    settings = get_settings()
    settings.require_runtime_secrets()
    session_factory = get_session_factory()

    with session_factory() as db:
        client = db.query(OAuthClient).filter(OAuthClient.client_id == client_id).first()
        if client is None:
            raise HTTPException(status_code=400, detail="Unknown client_id.")

        token_hash = hash_stored_token(refresh_token, settings.jwt_secret)
        token_row = db.query(RefreshToken).filter(RefreshToken.token_hash == token_hash).first()
        if token_row is None:
            raise HTTPException(status_code=400, detail="Invalid refresh_token.")
        if token_row.client_id != client_id:
            raise HTTPException(status_code=400, detail="refresh_token client mismatch.")
        if token_row.revoked_at is not None:
            raise HTTPException(status_code=400, detail="refresh_token revoked.")
        if token_row.expires_at < datetime.utcnow():
            raise HTTPException(status_code=400, detail="refresh_token expired.")

        user = db.query(User).filter(User.id == token_row.user_id, User.is_active.is_(True)).first()
        if user is None:
            raise HTTPException(status_code=400, detail="User not found or inactive.")

        access_token, expires_in = create_access_token(
            settings=settings,
            user_id=user.id,
            username=user.username,
            client_id=client_id,
            scope=token_row.scope or "",
        )

        # Rotate refresh token.
        token_row.revoked_at = datetime.utcnow()
        new_refresh_token = _issue_refresh_token(
            db=db,
            settings=settings,
            client_id=client_id,
            user_id=user.id,
            scope=token_row.scope or "",
        )
        db.commit()

    return JSONResponse(
        {
            "access_token": access_token,
            "refresh_token": new_refresh_token,
            "token_type": "Bearer",
            "expires_in": expires_in,
            "scope": token_row.scope or "",
        }
    )


def _issue_refresh_token(*, db, settings: GatewaySettings, client_id: str, user_id: int, scope: str) -> str:
    raw_value = new_secret_token()
    token_hash = hash_stored_token(raw_value, settings.jwt_secret)
    expires_at = datetime.utcnow() + timedelta(seconds=settings.refresh_token_ttl_seconds)
    row = RefreshToken(
        token_hash=token_hash,
        client_id=client_id,
        user_id=user_id,
        scope=scope,
        expires_at=expires_at,
    )
    db.add(row)
    return raw_value


def _validate_authorize_request(db, params: Dict[str, str]) -> OAuthClient:
    response_type = (params.get("response_type") or "").strip()
    client_id = (params.get("client_id") or "").strip()
    redirect_uri = (params.get("redirect_uri") or "").strip()
    state = (params.get("state") or "").strip()
    code_challenge = (params.get("code_challenge") or "").strip()
    code_challenge_method = (params.get("code_challenge_method") or "").strip()

    if response_type != "code":
        raise HTTPException(status_code=400, detail="response_type must be 'code'.")
    if not client_id:
        raise HTTPException(status_code=400, detail="client_id is required.")
    if not redirect_uri:
        raise HTTPException(status_code=400, detail="redirect_uri is required.")
    if not state:
        raise HTTPException(status_code=400, detail="state is required.")
    if not code_challenge:
        raise HTTPException(status_code=400, detail="code_challenge is required.")
    if code_challenge_method.upper() != "S256":
        raise HTTPException(status_code=400, detail="code_challenge_method must be S256.")

    client = db.query(OAuthClient).filter(OAuthClient.client_id == client_id).first()
    if client is None:
        raise HTTPException(status_code=400, detail="Unknown client_id.")
    if redirect_uri not in client.redirect_uris():
        raise HTTPException(status_code=400, detail="Invalid redirect_uri for client.")
    return client


def _require_gateway_bearer(request: Request) -> Dict[str, str]:
    auth_header = request.headers.get("Authorization") or ""
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token.")
    token = auth_header[len("Bearer ") :].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Missing bearer token.")

    settings = get_settings()
    try:
        claims = decode_access_token(token, settings)
    except ValueError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    return claims


async def _proxy_request_to_openai(
    *,
    settings: GatewaySettings,
    method: str,
    path: str,
    body: bytes | None,
    content_type: str | None,
) -> Response:
    url = settings.openai_upstream_base_url.rstrip("/") + path
    headers = {
        "Authorization": f"Bearer {settings.openai_api_key}",
        "Accept": "application/json",
    }
    if content_type:
        headers["Content-Type"] = content_type

    try:
        async with httpx.AsyncClient(timeout=60) as client:
            upstream = await client.request(
                method=method,
                url=url,
                headers=headers,
                content=body,
            )
    except httpx.HTTPError as error:
        raise HTTPException(status_code=502, detail=f"Upstream OpenAI request failed: {error.__class__.__name__}")

    media_type = upstream.headers.get("content-type", "application/json").split(";")[0]
    return Response(content=upstream.content, status_code=upstream.status_code, media_type=media_type)


async def _parse_urlencoded_body(request: Request) -> Dict[str, str]:
    raw_body = await request.body()
    parsed = parse_qs(raw_body.decode("utf-8"), keep_blank_values=True)
    return {key: values[-1] if values else "" for key, values in parsed.items()}


def _scope_contains(scope_str: str, name: str) -> bool:
    scopes = {part for part in (scope_str or "").split() if part}
    return name in scopes


def _render_login_form(*, values: Dict[str, str], error_message: str | None) -> str:
    hidden_keys = [
        "response_type",
        "client_id",
        "redirect_uri",
        "scope",
        "state",
        "code_challenge",
        "code_challenge_method",
    ]
    hidden_inputs = "\n".join(
        f'<input type="hidden" name="{html.escape(key)}" value="{html.escape(values.get(key, ""))}">'
        for key in hidden_keys
    )

    error_block = (
        f'<p style="color:#b91c1c;font-weight:600;">{html.escape(error_message)}</p>'
        if error_message
        else ""
    )
    client_id = html.escape(values.get("client_id", ""))
    redirect_uri = html.escape(values.get("redirect_uri", ""))
    scope = html.escape(values.get("scope", ""))
    return f"""<!doctype html>
<html>
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Genesis Gateway Login</title>
  </head>
  <body style="font-family: sans-serif; background:#f8fafc; margin:0; padding:2rem;">
    <div style="max-width:520px; margin:0 auto; background:white; padding:1.25rem 1.5rem; border-radius:12px; border:1px solid #e2e8f0;">
      <h2 style="margin-top:0;">Genesis Gateway Login</h2>
      <p style="color:#475569;">Sign in to authorize the local Genesis client.</p>
      <p style="font-size:0.9rem;color:#64748b;">Client: <code>{client_id}</code><br>Redirect: <code>{redirect_uri}</code><br>Scope: <code>{scope}</code></p>
      {error_block}
      <form method="post" action="/login">
        {hidden_inputs}
        <label style="display:block; margin-bottom:0.5rem;">Username</label>
        <input name="username" autocomplete="username" style="width:100%; padding:0.5rem; margin-bottom:0.75rem;">
        <label style="display:block; margin-bottom:0.5rem;">Password</label>
        <input name="password" type="password" autocomplete="current-password" style="width:100%; padding:0.5rem; margin-bottom:1rem;">
        <button type="submit" style="padding:0.6rem 1rem; background:#0f172a; color:white; border:none; border-radius:8px;">Log in and Authorize</button>
      </form>
    </div>
  </body>
</html>"""
