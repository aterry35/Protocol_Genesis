import os
import google.generativeai as genai
import openai
import anthropic
from dotenv import load_dotenv

load_dotenv()

class LLMClient:
    def __init__(self, provider=None, api_key=None, model=None):
        self.provider = provider or os.getenv("LLM_PROVIDER", "gemini")
        self.api_key = api_key
        self.model = model or os.getenv("LLM_MODEL", "gemini-1.5-pro")
        self.system_core = self.load_system_core()
        
        if not self.api_key:
             # Fallback to env if not passed explicitly
             self.api_key = os.getenv("LLM_API_KEY")
        
        # Provider-specific fallback
        if not self.api_key:
            if self.provider == "gemini":
                self.api_key = os.getenv("GOOGLE_API_KEY")
            elif self.provider == "openai":
                self.api_key = os.getenv("OPENAI_API_KEY")
            elif self.provider == "anthropic":
                self.api_key = os.getenv("ANTHROPIC_API_KEY")

        if self.provider == "openai":
            self.client = openai.OpenAI(api_key=self.api_key)
        elif self.provider == "anthropic":
            self.client = anthropic.Anthropic(api_key=self.api_key)
        elif self.provider == "gemini":
            genai.configure(api_key=self.api_key)
            self.client = genai.GenerativeModel(self.model)
        else:
            print(f"Warning: Unknown provider {self.provider}. Defaulting to Gemini structure.")
            genai.configure(api_key=self.api_key)
            self.client = genai.GenerativeModel(self.model)

    def load_system_core(self):
        try:
            # Assumes system_core.md is in the same directory as this script
            script_dir = os.path.dirname(os.path.abspath(__file__))
            core_path = os.path.join(script_dir, "system_core.md")
            with open(core_path, "r") as f:
                return f.read()
        except FileNotFoundError:
            print("Warning: src/system_core.md not found.")
            return ""

    def generate_response(self, agent_role_prompt, user_message):
        # Combine Core System Prompt with Agent Specific Role
        full_system_prompt = f"{self.system_core}\n\n=== CURRENT ROLE ===\n{agent_role_prompt}"
        
        try:
            if self.provider == "openai":
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": full_system_prompt},
                        {"role": "user", "content": user_message}
                    ]
                )
                return response.choices[0].message.content
                
            elif self.provider == "anthropic":
                response = self.client.messages.create(
                    model=self.model,
                    max_tokens=4096,
                    system=full_system_prompt,
                    messages=[
                        {"role": "user", "content": user_message}
                    ]
                )
                return response.content[0].text
                
            elif self.provider == "gemini":
                # Gemini doesn't have a "system" role in the messages list in the same way for all versions,
                # but modern generate_content supports system_instruction.
                # However, for broader compatibility via the python lib, simpler is often better.
                # We will prepend the system prompt to the user message or use system_instruction if available.
                
                # New method with system instruction
                model = genai.GenerativeModel(self.model, system_instruction=full_system_prompt)
                response = model.generate_content(user_message)
                return response.text
                
            else:
                return f"Error: Unsupported provider {self.provider}"

        except Exception as e:
            print(f"Error calling LLM ({self.provider}): {e}")
            return f"Error calling LLM: {str(e)}"
