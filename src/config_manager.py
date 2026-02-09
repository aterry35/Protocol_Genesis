import os
import json
from dotenv import load_dotenv, set_key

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
        current_telegram_token = os.getenv("TELEGRAM_BOT_TOKEN")

        if current_provider and current_api_key and current_telegram_token:
            print(f"Current Configuration:")
            print(f"  Provider: {current_provider}")
            print(f"  Model: {current_model}")
            print(f"  API Key: {'*' * 8}{current_api_key[-4:] if current_api_key else 'None'}")
            print(f"  Telegram Token: {'*' * 8}{current_telegram_token[-4:] if current_telegram_token else 'None'}")
            
            use_existing = input("\nUse existing configuration? (Y/n): ").strip().lower()
            if use_existing in ['', 'y', 'yes']:
                return {
                    "provider": current_provider,
                    "model": current_model,
                    "api_key": current_api_key,
                    "telegram_token": current_telegram_token
                }

        # New Configuration Flow
        print("\nSelect AI Core:")
        print(" [1] Google Gemini (Default)")
        print(" [2] OpenAI")
        print(" [3] Claude")
        
        choice = input("Choice [1]: ").strip()
        
        if choice == '2':
            provider = "openai"
            default_model = "gpt-4o"
        elif choice == '3':
            provider = "anthropic"
            default_model = "claude-3-opus-20240229"
        else:
            provider = "gemini"
            default_model = "gemini-3.0-pro"
            
        print(f"\nUsing Provider: {provider.upper()}")
        model = input(f"Enter Model Name [{default_model}]: ").strip()
        if not model:
            model = default_model
            
        api_key = input(f"Enter API Key for {provider.upper()}: ").strip()
        
        telegram_token = input("Enter Telegram Bot Token: ").strip()
        
        # Save to .env
        set_key(self.env_path, "LLM_PROVIDER", provider)
        set_key(self.env_path, "LLM_MODEL", model)
        set_key(self.env_path, "LLM_API_KEY", api_key)
        set_key(self.env_path, "TELEGRAM_BOT_TOKEN", telegram_token)
        
        # Also clean up old keys if switching providers (optional, but good for clarity)
        # For now, we will just use the unified LLM_API_KEY variable for simplicity across providers
        # or map it specifically if needed. The LLMEngine will read LLM_API_KEY.
        
        print("\nConfiguration Saved.\n")
        
        return {
            "provider": provider,
            "model": model,
            "api_key": api_key,
            "telegram_token": telegram_token
        }
