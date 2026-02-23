import os
import shutil
from dotenv import load_dotenv, set_key

from constants import DEFAULT_MODELS, DEFAULT_PROVIDER

class ConfigManager:
    def __init__(self, env_path=".env"):
        self.env_path = env_path
        load_dotenv(self.env_path)
        # Ensure .env file exists
        if not os.path.exists(self.env_path):
             open(self.env_path, 'w').close()

    def run_setup(self):
        print("\n=== Genisis Configuration ===\n")
        
        # Check if config exists
        current_provider = os.getenv("LLM_PROVIDER")
        current_model = os.getenv("LLM_MODEL")
        current_api_key = os.getenv("LLM_API_KEY")
        current_auth_profile = os.getenv("LLM_AUTH_PROFILE")
        current_telegram_token = os.getenv("TELEGRAM_BOT_TOKEN")
        current_codex_cli_bin = os.getenv("CODEX_CLI_BIN") or "codex"

        has_llm_auth = bool(current_api_key) or bool(current_auth_profile)
        if current_provider == "codex-cli":
            has_llm_auth = bool(shutil.which(current_codex_cli_bin))
        if current_provider and has_llm_auth and current_telegram_token:
            print(f"Current Configuration:")
            print(f"  Provider: {current_provider}")
            print(f"  Model: {current_model}")
            if current_provider == "codex-cli":
                print(f"  Codex CLI: {current_codex_cli_bin}")
                print("  Auth: codex login (local Codex CLI credentials)")
            else:
                print(f"  API Key: {'*' * 8}{current_api_key[-4:] if current_api_key else 'None'}")
            if current_auth_profile:
                print(f"  OAuth Profile: {current_auth_profile}")
            print(f"  Telegram Token: {'*' * 8}{current_telegram_token[-4:] if current_telegram_token else 'None'}")
            
            use_existing = input("\nUse existing configuration? (Y/n): ").strip().lower()
            if use_existing in ['', 'y', 'yes']:
                return {
                    "provider": current_provider,
                    "model": current_model,
                    "api_key": current_api_key,
                    "auth_profile": current_auth_profile,
                    "telegram_token": current_telegram_token
                }

        # New Configuration Flow
        if current_provider == "openai-codex" and current_auth_profile:
            provider = "openai-codex"
            default_model = current_model or DEFAULT_MODELS["openai-codex"]
            print("Reusing existing OAuth LLM profile: openai-codex")
        elif current_provider == "codex-cli":
            provider = "codex-cli"
            default_model = current_model or DEFAULT_MODELS["codex-cli"]
            print("Reusing existing LLM backend: codex-cli")
        else:
            print("\nSelect AI Core:")
            print(" [1] Google Gemini (Default)")
            print(" [2] OpenAI")
            print(" [3] Claude")
            print(" [4] Codex CLI (official ChatGPT/Codex login)")
            
            choice = input("Choice [1]: ").strip()
            
            if choice == '2':
                provider = "openai"
                default_model = DEFAULT_MODELS["openai"]
            elif choice == '3':
                provider = "anthropic"
                default_model = DEFAULT_MODELS["anthropic"]
            elif choice == '4':
                provider = "codex-cli"
                default_model = DEFAULT_MODELS["codex-cli"]
            else:
                provider = DEFAULT_PROVIDER
                default_model = DEFAULT_MODELS[DEFAULT_PROVIDER]
            
        print(f"\nUsing Provider: {provider.upper()}")
        model = input(f"Enter Model Name [{default_model}]: ").strip()
        if not model:
            model = default_model
            
        if provider == "openai-codex" and current_auth_profile:
            api_key = current_api_key or ""
            print(f"Using OAuth profile: {current_auth_profile} (no API key required)")
        elif provider == "codex-cli":
            api_key = ""
            codex_cli_bin = input(f"Codex CLI command path [codex]: ").strip() or "codex"
            set_key(self.env_path, "CODEX_CLI_BIN", codex_cli_bin)
            print(
                "Using official Codex CLI backend. Ensure you have authenticated with "
                "`codex login` before running Genesis."
            )
        else:
            api_key = input(f"Enter API Key for {provider.upper()}: ").strip()
            codex_cli_bin = current_codex_cli_bin
        
        telegram_token = input("Enter Telegram Bot Token: ").strip()
        
        # Save to .env
        set_key(self.env_path, "LLM_PROVIDER", provider)
        set_key(self.env_path, "LLM_MODEL", model)
        set_key(self.env_path, "LLM_API_KEY", api_key)
        set_key(self.env_path, "TELEGRAM_BOT_TOKEN", telegram_token)
        if provider == "codex-cli":
            set_key(self.env_path, "LLM_AUTH_PROFILE", "")

        # Also clean up old keys if switching providers (optional, but good for clarity)
        # For now, we will just use the unified LLM_API_KEY variable for simplicity across providers
        # or map it specifically if needed. The LLMEngine will read LLM_API_KEY.
        
        print("\nConfiguration Saved.\n")
        
        return {
            "provider": provider,
            "model": model,
            "api_key": api_key,
            "auth_profile": (current_auth_profile if provider == "openai-codex" else ""),
            "telegram_token": telegram_token
        }


if __name__ == "__main__":
    ConfigManager().run_setup()
