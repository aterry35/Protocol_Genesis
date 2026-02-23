from __future__ import annotations

import argparse
import getpass
from typing import Optional
from urllib.parse import urlencode
import secrets

import httpx

from .config import get_settings
from .db import OAuthClient, User, get_session_factory, init_db
from .oauth_utils import generate_pkce_pair, parse_redirect_callback_url
from .security import hash_password


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m gateway.manage", description="Genesis Gateway management CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_client = sub.add_parser("create-client", help="Create or update a local OAuth client registration.")
    p_client.add_argument("--client-id", required=True)
    p_client.add_argument("--redirect-uri", action="append", required=True, dest="redirect_uris")
    p_client.set_defaults(func=cmd_create_client)

    p_user = sub.add_parser("create-user", help="Create or update a local gateway user.")
    p_user.add_argument("--username", required=True)
    p_user.add_argument("--password")
    p_user.set_defaults(func=cmd_create_user)

    p_auth_link = sub.add_parser("auth-link", help="Generate a local OAuth authorize URL with PKCE.")
    p_auth_link.add_argument("--client-id", required=True)
    p_auth_link.add_argument("--redirect-uri", required=True)
    p_auth_link.add_argument("--scope", default="openid profile offline_access")
    p_auth_link.add_argument("--gateway-base-url", default=None)
    p_auth_link.set_defaults(func=cmd_auth_link)

    p_exchange = sub.add_parser("exchange", help="Exchange a pasted redirect URL for tokens and run a /v1/models test.")
    p_exchange.add_argument("--paste-url", default=None)
    p_exchange.add_argument("--expected-state", required=True)
    p_exchange.add_argument("--code-verifier", required=True)
    p_exchange.add_argument("--client-id", default="genesis-cli")
    p_exchange.add_argument("--redirect-uri", default="http://localhost:8765/callback")
    p_exchange.add_argument("--gateway-base-url", default=None)
    p_exchange.set_defaults(func=cmd_exchange)

    return parser


def cmd_create_client(args: argparse.Namespace) -> int:
    init_db()
    session_factory = get_session_factory()
    with session_factory() as db:
        client = db.query(OAuthClient).filter(OAuthClient.client_id == args.client_id).first()
        created = False
        if client is None:
            client = OAuthClient(client_id=args.client_id)
            db.add(client)
            created = True
        client.set_redirect_uris(list(args.redirect_uris))
        db.commit()

    action = "Created" if created else "Updated"
    print(f"{action} client: {args.client_id}")
    for uri in args.redirect_uris:
        print(f"  redirect_uri: {uri}")
    return 0


def cmd_create_user(args: argparse.Namespace) -> int:
    password = args.password or getpass.getpass("Password: ")
    if not password:
        print("Password is required.")
        return 2

    init_db()
    session_factory = get_session_factory()
    with session_factory() as db:
        user = db.query(User).filter(User.username == args.username).first()
        created = False
        if user is None:
            user = User(username=args.username)
            db.add(user)
            created = True
        user.password_hash = hash_password(password)
        user.is_active = True
        db.commit()

    print(f"{'Created' if created else 'Updated'} user: {args.username}")
    return 0


def cmd_auth_link(args: argparse.Namespace) -> int:
    settings = get_settings()
    base_url = (args.gateway_base_url or settings.base_url).rstrip("/")
    verifier, challenge = generate_pkce_pair()
    state = secrets.token_urlsafe(32)
    query = {
        "response_type": "code",
        "client_id": args.client_id,
        "redirect_uri": args.redirect_uri,
        "scope": args.scope,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    auth_url = f"{base_url}/oauth/authorize?{urlencode(query)}"

    print("Authorization URL (open in browser):")
    print(auth_url)
    print("")
    print("Expected state (keep for exchange step):")
    print(state)
    print("")
    print("Code verifier (keep for exchange step):")
    print(verifier)
    print("")
    print("Do not save these values to shared logs or commit them.")
    return 0


def cmd_exchange(args: argparse.Namespace) -> int:
    base_url = (args.gateway_base_url or get_settings().base_url).rstrip("/")
    pasted_url = args.paste_url or input("Paste redirected URL: ").strip()

    try:
        callback = parse_redirect_callback_url(pasted_url, expected_state=args.expected_state)
    except ValueError as error:
        print(f"Callback validation failed: {error}")
        return 2
    finally:
        pasted_url = ""

    token_url = f"{base_url}/oauth/token"
    models_url = f"{base_url}/v1/models"

    try:
        with httpx.Client(timeout=20) as client:
            token_resp = client.post(
                token_url,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                data={
                    "grant_type": "authorization_code",
                    "code": callback.code,
                    "client_id": args.client_id,
                    "redirect_uri": args.redirect_uri,
                    "code_verifier": args.code_verifier,
                },
            )
            print(f"Token exchange HTTP status: {token_resp.status_code}")
            if token_resp.status_code != 200:
                return 1

            token_payload = token_resp.json()
            access_token = token_payload.get("access_token")
            if not isinstance(access_token, str) or not access_token:
                print("Token exchange failed: no access_token in response.")
                return 1

            models_resp = client.get(
                models_url,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            print(f"/v1/models HTTP status: {models_resp.status_code}")
            if models_resp.status_code == 200:
                try:
                    payload = models_resp.json()
                    data = payload.get("data")
                    count = len(data) if isinstance(data, list) else 0
                    print(f"/v1/models success (model count: {count})")
                except Exception:
                    print("/v1/models success (response received)")
            else:
                print("/v1/models request failed.")
                return 1
    except httpx.HTTPError as error:
        print(f"Gateway exchange/test failed: {error.__class__.__name__}")
        return 1

    print("OAuth flow + gateway proxy test succeeded.")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        print("\nOperation cancelled.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
