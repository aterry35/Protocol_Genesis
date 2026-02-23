import argparse
import os
import secrets
import shutil
import subprocess
from typing import Optional

from dotenv import set_key

from auth.callback import parse_oauth_callback_url
from auth.models import ModelsListError, list_models_for_profile
from auth.pkce import generate_pkce_pair
from auth.providers.base import ProviderConfigError, TokenExchangeError
from auth.providers.openai_codex import OpenAICodexOAuthProvider
from auth.store import AuthStore, AuthStoreError


SUPPORTED_PROFILES = ("codex-cli", "openai-codex")
DEFAULT_OAUTH_PROFILE_NAME = "openai-codex:default"
DEFAULT_MODEL_FALLBACK = "gpt-4o-mini"
DEFAULT_CODEX_CLI_MODEL = "gpt-5"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="genesis", description="Genesis CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    configure_parser = subparsers.add_parser(
        "configure",
        help="Configure LLM auth/backend settings and local runtime profile settings.",
    )
    configure_parser.add_argument(
        "--profile",
        choices=SUPPORTED_PROFILES,
        help="LLM backend/profile to configure (default: interactive prompt).",
    )
    configure_parser.add_argument(
        "--no-write-env",
        action="store_true",
        help="Do not update the local .env with non-secret runtime profile selection.",
    )
    configure_parser.set_defaults(func=cmd_configure)

    run_parser = subparsers.add_parser(
        "run",
        help="Run Genesis runtime (Telegram bot).",
    )
    run_parser.set_defaults(func=cmd_run)

    return parser


def cmd_configure(args: argparse.Namespace) -> int:
    provider_profile = args.profile or _prompt_profile_choice()
    if provider_profile == "codex-cli":
        return _configure_codex_cli(args)
    if provider_profile != "openai-codex":
        print(f"Unsupported profile: {provider_profile}")
        return 2
    oauth_profile_name = DEFAULT_OAUTH_PROFILE_NAME

    try:
        provider = OpenAICodexOAuthProvider.from_env()
    except ProviderConfigError as error:
        print(f"OAuth provider configuration error: {error}")
        print(
            "Set provider endpoints/client details via environment variables before running "
            "`genesis configure`."
        )
        return 2

    code_verifier, code_challenge = generate_pkce_pair()
    state = secrets.token_urlsafe(32)
    redirect_uri = provider.redirect_uri
    scopes = provider.scopes

    authorize_url = provider.build_authorize_url(
        state=state,
        code_challenge=code_challenge,
        redirect_uri=redirect_uri,
        scopes=scopes,
    )

    print("\n=== Genesis OAuth Configuration ===\n")
    print(f"Profile Type: {provider_profile}")
    print(f"Stored OAuth Profile Name: {oauth_profile_name}")
    print(f"Redirect URI (register this with the provider): {redirect_uri}")
    print("Scopes: " + " ".join(scopes))
    print("\n1) Open this authorization URL in your browser.")
    print("2) Sign in and approve access.")
    print("3) Copy the final redirected URL from the browser and paste it below.\n")
    print("Authorization URL:\n")
    print(authorize_url)
    print("")

    pasted_redirect_url = input("Paste redirected URL: ").strip()
    try:
        callback = parse_oauth_callback_url(pasted_redirect_url, expected_state=state)
    except ValueError as error:
        print(f"OAuth callback validation failed: {error}")
        return 2
    finally:
        # Do not log or persist the pasted redirect URL.
        pasted_redirect_url = ""

    try:
        token_set = provider.exchange_code_for_tokens(
            code=callback.code,
            code_verifier=code_verifier,
            redirect_uri=redirect_uri,
        )
    except TokenExchangeError as error:
        print(f"Token exchange failed: {error}")
        return 2
    except OSError as error:
        print(f"Token exchange failed due to local I/O error: {error}")
        return 2

    try:
        store = AuthStore()
        store.upsert_oauth_profile(
            profile_name=oauth_profile_name,
            provider_name=provider.name,
            provider_config=provider.to_store_config(),
            tokens=token_set,
            metadata={"configured_via": "genesis configure"},
        )
    except AuthStoreError as error:
        print(f"Failed to save OAuth credentials: {error}")
        return 2

    selected_model = _configure_default_model_with_discovery(
        oauth_profile_name=oauth_profile_name
    )

    if not args.no_write_env:
        _write_runtime_env_profile(
            profile_name=oauth_profile_name,
            model_name=selected_model,
        )

    print("\nOAuth profile configured successfully.")
    print(f"Stored local credentials in: {store.store_path}")
    print(f"Default model: {selected_model}")
    if not args.no_write_env:
        print("Updated local .env with non-secret runtime profile selection.")
    print("No secrets were printed.")
    return 0


def cmd_run(_args: argparse.Namespace) -> int:
    from main import run_main

    run_main()
    return 0


def _prompt_profile_choice() -> str:
    print("\nSelect LLM backend/profile to configure:")
    print(" [1] codex-cli (official Codex CLI / ChatGPT sign-in) [Recommended]")
    print(" [2] openai-codex (custom OAuth profile via PKCE)")
    choice = input("Choice [1]: ").strip()
    if choice in ("", "1"):
        return "codex-cli"
    if choice == "2":
        return "openai-codex"
    if choice in SUPPORTED_PROFILES:
        return choice
    return choice


def _configure_codex_cli(args: argparse.Namespace) -> int:
    codex_bin = (os.getenv("CODEX_CLI_BIN") or "codex").strip() or "codex"
    current_model = (os.getenv("LLM_MODEL") or "").strip() or DEFAULT_CODEX_CLI_MODEL

    print("\n=== Genesis Codex CLI Configuration (Official) ===\n")
    print("This mode uses the official Codex CLI local login (ChatGPT/Codex sign-in).")
    print("Genesis will not store an OpenAI API key for this mode.")

    if shutil.which(codex_bin):
        print(f"\nCodex CLI command found: {codex_bin}")
        _print_codex_cli_diagnostics(codex_bin)
    else:
        print(f"\nCodex CLI command not found on PATH: {codex_bin}")
        print("Install Codex CLI and run `codex login` before using `genesis run`.")

    entered_bin = input(f"Codex CLI command path [{codex_bin}]: ").strip()
    if entered_bin:
        codex_bin = entered_bin
    model_name = input(f"Default model [{current_model}]: ").strip() or current_model

    if not args.no_write_env:
        _write_codex_cli_env(model_name=model_name, codex_bin=codex_bin)

    print("\nCodex CLI backend configured.")
    print(f"Provider: codex-cli")
    print(f"Model: {model_name}")
    print(f"CLI Command: {codex_bin}")
    if not args.no_write_env:
        print("Updated local .env with non-secret runtime configuration.")
    print("Next step: run `codex login` (if not already logged in), then `./genesis run`.")
    return 0


def _configure_default_model_with_discovery(oauth_profile_name: str) -> str:
    existing_env_model = (os.getenv("LLM_MODEL") or "").strip() or None

    print("\nDiscovering available models...")
    try:
        model_ids_in_response_order = list_models_for_profile(oauth_profile_name)
    except ModelsListError as error:
        print(f"Could not fetch model list automatically: {error}")
        return _prompt_model_fallback(existing_env_model)

    if not model_ids_in_response_order:
        print("Models endpoint returned no model IDs.")
        return _prompt_model_fallback(existing_env_model)

    selected_model = _prompt_model_selection(model_ids_in_response_order)
    return selected_model


def _prompt_model_selection(model_ids_in_response_order: list[str]) -> str:
    sorted_model_ids = sorted(model_ids_in_response_order)
    recommended = _recommend_model(model_ids_in_response_order)

    print("\nAvailable models:")
    for index, model_id in enumerate(sorted_model_ids, start=1):
        marker = " (recommended)" if model_id == recommended else ""
        print(f" [{index}] {model_id}{marker}")

    while True:
        raw_choice = input(f"Select default model [Enter={recommended}]: ").strip()
        if not raw_choice:
            return recommended

        if raw_choice.isdigit():
            selected_index = int(raw_choice)
            if 1 <= selected_index <= len(sorted_model_ids):
                return sorted_model_ids[selected_index - 1]
            print("Invalid selection number. Try again.")
            continue

        if raw_choice in sorted_model_ids:
            return raw_choice

        print("Unknown model ID. Enter a number from the list or an exact model ID.")


def _prompt_model_fallback(existing_env_model: Optional[str]) -> str:
    fallback_default = existing_env_model or DEFAULT_MODEL_FALLBACK
    while True:
        raw_choice = input(
            f"Enter default model ID manually [Enter={fallback_default}]: "
        ).strip()
        if not raw_choice:
            return fallback_default
        return raw_choice


def _recommend_model(model_ids_in_response_order: list[str]) -> str:
    for model_id in model_ids_in_response_order:
        if "codex" in model_id.lower():
            return model_id
    return model_ids_in_response_order[0]


def _write_runtime_env_profile(profile_name: str, model_name: str):
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env_path = os.path.join(project_root, ".env")
    if not os.path.exists(env_path):
        open(env_path, "a", encoding="utf-8").close()

    # Non-secret configuration only. Secrets/tokens are stored outside the repo.
    set_key(env_path, "LLM_PROVIDER", "openai-codex")
    set_key(env_path, "LLM_AUTH_PROFILE", profile_name)
    set_key(env_path, "LLM_MODEL", model_name)


def _write_codex_cli_env(*, model_name: str, codex_bin: str):
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env_path = os.path.join(project_root, ".env")
    if not os.path.exists(env_path):
        open(env_path, "a", encoding="utf-8").close()

    # Non-secret configuration only. Codex CLI handles its own local auth.
    set_key(env_path, "LLM_PROVIDER", "codex-cli")
    set_key(env_path, "LLM_MODEL", model_name)
    set_key(env_path, "CODEX_CLI_BIN", codex_bin)
    set_key(env_path, "LLM_API_KEY", "")
    set_key(env_path, "LLM_AUTH_PROFILE", "")


def _print_codex_cli_diagnostics(codex_bin: str):
    for label, command in (
        ("Version", [codex_bin, "--version"]),
        ("Login status", [codex_bin, "login", "status"]),
    ):
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue

        output = (result.stdout or "").strip() or (result.stderr or "").strip()
        if not output:
            continue
        first_line = output.splitlines()[0].strip()
        print(f"{label}: {first_line}")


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
