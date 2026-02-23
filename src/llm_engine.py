import os
import time
import uuid
from typing import Any, Dict, Optional

from dotenv import load_dotenv

from auth.broker import AuthBroker
from codex_cli_backend import CodexCLIError, run_codex_exec
from constants import DEFAULT_MODELS, DEFAULT_PROVIDER

try:
    from core.observability import get_observability_store
except Exception:  # pragma: no cover - observability must remain optional
    get_observability_store = None  # type: ignore[assignment]

try:
    import openai
except ImportError:  # pragma: no cover - optional dependency by provider
    openai = None

try:
    import anthropic
except ImportError:  # pragma: no cover - optional dependency by provider
    anthropic = None

try:
    from google import genai
    from google.genai import types as genai_types
except ImportError:  # pragma: no cover - optional dependency by provider
    genai = None
    genai_types = None

load_dotenv()


class LLMClient:
    def __init__(self, provider: Optional[str] = None, api_key: Optional[str] = None, model: Optional[str] = None):
        self.provider = (provider or os.getenv("LLM_PROVIDER", DEFAULT_PROVIDER)).lower()
        self.api_key = api_key
        self.model = model or os.getenv("LLM_MODEL") or DEFAULT_MODELS.get(
            self.provider, DEFAULT_MODELS[DEFAULT_PROVIDER]
        )
        self.system_core = self.load_system_core()
        self.last_usage: Dict[str, Any] = {}
        self.auth_broker: Optional[AuthBroker] = None
        self.oauth_profile: Optional[str] = None
        self.openai_base_url = os.getenv("OPENAI_CODEX_BASE_URL") or os.getenv("OPENAI_BASE_URL")
        self.observability = get_observability_store() if callable(get_observability_store) else None

        if self.provider == "openai-codex":
            self.oauth_profile = (
                os.getenv("LLM_AUTH_PROFILE") or "openai-codex:default"
            ).strip()
            if not self.oauth_profile:
                self.oauth_profile = "openai-codex:default"
            self.auth_broker = AuthBroker()
        elif not self.api_key:
            self.api_key = os.getenv("LLM_API_KEY")

        if self.provider != "openai-codex" and not self.api_key:
            if self.provider == "gemini":
                self.api_key = os.getenv("GOOGLE_API_KEY")
            elif self.provider == "openai":
                self.api_key = os.getenv("OPENAI_API_KEY")
            elif self.provider == "anthropic":
                self.api_key = os.getenv("ANTHROPIC_API_KEY")

        if self.provider == "openai":
            if openai is None:
                raise ImportError("openai package is required for provider=openai.")
            self.client = openai.OpenAI(api_key=self.api_key)
        elif self.provider == "openai-codex":
            if openai is None:
                raise ImportError("openai package is required for provider=openai-codex.")
            self.client = None
        elif self.provider == "codex-cli":
            self.client = None
        elif self.provider == "anthropic":
            if anthropic is None:
                raise ImportError("anthropic package is required for provider=anthropic.")
            self.client = anthropic.Anthropic(api_key=self.api_key)
        elif self.provider == "gemini":
            if genai is None:
                raise ImportError("google-genai package is required for provider=gemini.")
            self.client = genai.Client(api_key=self.api_key)
        else:
            raise ValueError(f"Unsupported provider: {self.provider}")

    def get_last_usage(self) -> Dict[str, Any]:
        return dict(self.last_usage)

    def load_system_core(self) -> str:
        try:
            script_dir = os.path.dirname(os.path.abspath(__file__))
            core_path = os.path.join(script_dir, "system_core.md")
            with open(core_path, "r", encoding="utf-8") as file_obj:
                return file_obj.read()
        except FileNotFoundError:
            print("Warning: src/system_core.md not found.")
            return ""

    def _capture_usage(self, response: Any):
        usage = {}
        if hasattr(response, "usage") and response.usage is not None:
            raw_usage = response.usage
            if hasattr(raw_usage, "model_dump"):
                usage = raw_usage.model_dump()
            elif isinstance(raw_usage, dict):
                usage = raw_usage
        elif hasattr(response, "usage_metadata") and response.usage_metadata is not None:
            raw_usage = response.usage_metadata
            usage = {
                "prompt_token_count": getattr(raw_usage, "prompt_token_count", None),
                "candidates_token_count": getattr(
                    raw_usage, "candidates_token_count", None
                ),
                "total_token_count": getattr(raw_usage, "total_token_count", None),
            }
        self.last_usage = {k: v for k, v in usage.items() if v is not None}

    def _extract_gemini_text(self, response: Any) -> str:
        direct = getattr(response, "text", None)
        if isinstance(direct, str) and direct.strip():
            return direct

        candidates = getattr(response, "candidates", None)
        if not candidates:
            return ""

        chunks = []
        for candidate in candidates:
            content = getattr(candidate, "content", None)
            if not content:
                continue
            parts = getattr(content, "parts", None) or []
            for part in parts:
                text = getattr(part, "text", None)
                if isinstance(text, str) and text.strip():
                    chunks.append(text)
        return "\n".join(chunks).strip()

    def _build_openai_client(self):
        if openai is None:
            raise ImportError("openai package is required for OpenAI providers.")

        if self.provider == "openai-codex":
            if self.auth_broker is None or not self.oauth_profile:
                raise RuntimeError("OAuth broker is not configured for provider=openai-codex.")
            access_token = self.auth_broker.get_access_token(self.oauth_profile)
            kwargs: Dict[str, Any] = {"api_key": access_token}
            if self.openai_base_url:
                kwargs["base_url"] = self.openai_base_url
            return openai.OpenAI(**kwargs)

        return self.client

    def _generate_via_codex_cli(self, full_system_prompt: str, user_message: str) -> str:
        codex_prompt = (
            f"{full_system_prompt}\n\n"
            "=== USER MESSAGE ===\n"
            f"{user_message}\n\n"
            "Return only the final response content for the user request above. "
            "If a structured format is requested (for example JSON), return only that format."
        )
        response_text = run_codex_exec(codex_prompt, model=self.model)
        self.last_usage = {}
        return response_text

    def generate_response(self, agent_role_prompt: str, user_message: str) -> str:
        full_system_prompt = f"{self.system_core}\n\n=== CURRENT ROLE ===\n{agent_role_prompt}"
        correlation_id = uuid.uuid4().hex[:12]
        started_at = time.time()
        self._log_obs_event(
            event_type="llm_request_started",
            status="start",
            correlation_id=correlation_id,
            prompt_text=self._build_observability_prompt(agent_role_prompt, user_message),
            metadata={"system_core_included": bool(self.system_core)},
        )

        try:
            if self.provider == "codex-cli":
                output = self._generate_via_codex_cli(full_system_prompt, user_message)
                self._log_obs_event(
                    event_type="llm_request_completed",
                    status="ok",
                    correlation_id=correlation_id,
                    duration_ms=int((time.time() - started_at) * 1000),
                    prompt_text=self._build_observability_prompt(agent_role_prompt, user_message),
                    response_text=output,
                    metadata={"usage": self.get_last_usage()},
                )
                return output

            if self.provider in {"openai", "openai-codex"}:
                openai_client = self._build_openai_client()
                response = openai_client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": full_system_prompt},
                        {"role": "user", "content": user_message},
                    ],
                )
                self._capture_usage(response)
                output = response.choices[0].message.content
                self._log_obs_event(
                    event_type="llm_request_completed",
                    status="ok",
                    correlation_id=correlation_id,
                    duration_ms=int((time.time() - started_at) * 1000),
                    prompt_text=self._build_observability_prompt(agent_role_prompt, user_message),
                    response_text=output,
                    metadata={"usage": self.get_last_usage()},
                )
                return output

            if self.provider == "anthropic":
                response = self.client.messages.create(
                    model=self.model,
                    max_tokens=4096,
                    system=full_system_prompt,
                    messages=[{"role": "user", "content": user_message}],
                )
                self._capture_usage(response)
                output = response.content[0].text
                self._log_obs_event(
                    event_type="llm_request_completed",
                    status="ok",
                    correlation_id=correlation_id,
                    duration_ms=int((time.time() - started_at) * 1000),
                    prompt_text=self._build_observability_prompt(agent_role_prompt, user_message),
                    response_text=output,
                    metadata={"usage": self.get_last_usage()},
                )
                return output

            if self.provider == "gemini":
                config = None
                if genai_types is not None:
                    config = genai_types.GenerateContentConfig(
                        system_instruction=full_system_prompt
                    )
                response = self.client.models.generate_content(
                    model=self.model,
                    contents=user_message,
                    config=config,
                )
                self._capture_usage(response)
                output = self._extract_gemini_text(response)
                self._log_obs_event(
                    event_type="llm_request_completed",
                    status="ok",
                    correlation_id=correlation_id,
                    duration_ms=int((time.time() - started_at) * 1000),
                    prompt_text=self._build_observability_prompt(agent_role_prompt, user_message),
                    response_text=output,
                    metadata={"usage": self.get_last_usage()},
                )
                return output

            error_output = f"Error: Unsupported provider {self.provider}"
            self._log_obs_event(
                event_type="llm_request_failed",
                status="error",
                correlation_id=correlation_id,
                duration_ms=int((time.time() - started_at) * 1000),
                prompt_text=self._build_observability_prompt(agent_role_prompt, user_message),
                error_text=error_output,
            )
            return error_output
        except CodexCLIError as error:
            print(f"Error calling LLM ({self.provider}): {error}")
            self._log_obs_event(
                event_type="llm_request_failed",
                status="error",
                correlation_id=correlation_id,
                duration_ms=int((time.time() - started_at) * 1000),
                prompt_text=self._build_observability_prompt(agent_role_prompt, user_message),
                error_text=str(error),
            )
            return f"Error calling LLM: {error}"
        except Exception as error:
            print(f"Error calling LLM ({self.provider}): {error}")
            self._log_obs_event(
                event_type="llm_request_failed",
                status="error",
                correlation_id=correlation_id,
                duration_ms=int((time.time() - started_at) * 1000),
                prompt_text=self._build_observability_prompt(agent_role_prompt, user_message),
                error_text=str(error),
            )
            return f"Error calling LLM: {error}"

    def _build_observability_prompt(self, agent_role_prompt: str, user_message: str) -> str:
        return (
            "=== ROLE PROMPT ===\n"
            f"{agent_role_prompt}\n\n"
            "=== USER MESSAGE ===\n"
            f"{user_message}"
        )

    def _log_obs_event(
        self,
        *,
        event_type: str,
        status: str,
        correlation_id: str,
        duration_ms: Optional[int] = None,
        prompt_text: Optional[str] = None,
        response_text: Optional[str] = None,
        error_text: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        if self.observability is None:
            return
        self.observability.log_event(
            source="llm_engine",
            event_type=event_type,
            status=status,
            provider=self.provider,
            model=self.model,
            agent=self._infer_agent_name_from_role(prompt_text),
            stage="generate_response",
            correlation_id=correlation_id,
            duration_ms=duration_ms,
            prompt_text=prompt_text,
            response_text=response_text,
            error_text=error_text,
            metadata=metadata or {},
        )

    @staticmethod
    def _infer_agent_name_from_role(prompt_text: Optional[str]) -> Optional[str]:
        text = (prompt_text or "").lower()
        if "genesisdevagent" in text or "dev agent" in text:
            return "GenesisDevAgent"
        if "=== role prompt ===" in text:
            return "GenesisAgent"
        return None
