import json
from dataclasses import dataclass
from typing import Any, Dict


ALLOWED_AGENTS = {"sysadmin", "concierge", "shadow"}


class CommandValidationError(ValueError):
    """Raised when an LLM command does not match the required schema."""


def strip_markdown_fences(raw_text: str) -> str:
    text = raw_text.strip()
    if text.startswith("```json"):
        text = text[7:]
    elif text.startswith("```"):
        text = text[3:]

    if text.endswith("```"):
        text = text[:-3]
    return text.strip()


def extract_json_payload(raw_text: str) -> Dict[str, Any]:
    cleaned = strip_markdown_fences(raw_text)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        first_brace = cleaned.find("{")
        last_brace = cleaned.rfind("}")
        if first_brace == -1 or last_brace == -1 or last_brace <= first_brace:
            raise
        candidate = cleaned[first_brace : last_brace + 1]
        return json.loads(candidate)


@dataclass(frozen=True)
class CoordinatorCommand:
    delegate_to: str
    args: str

    @classmethod
    def from_payload(cls, payload: Dict[str, Any]) -> "CoordinatorCommand":
        delegate_to = payload.get("delegate_to")
        args = payload.get("args")

        if not isinstance(delegate_to, str) or not delegate_to.strip():
            raise CommandValidationError("Missing or invalid delegate_to.")
        if not isinstance(args, str):
            raise CommandValidationError("Missing or invalid args.")

        normalized_agent = delegate_to.strip().lower()
        if normalized_agent not in ALLOWED_AGENTS:
            raise CommandValidationError(
                f"delegate_to must be one of {sorted(ALLOWED_AGENTS)}."
            )
        return cls(delegate_to=normalized_agent, args=args.strip())


@dataclass(frozen=True)
class SysadminFindFileCommand:
    filename: str

    @classmethod
    def from_payload(cls, payload: Dict[str, Any]) -> "SysadminFindFileCommand":
        action = payload.get("action")
        filename = payload.get("filename")

        if action != "find_file":
            raise CommandValidationError("Unsupported sysadmin action.")
        if not isinstance(filename, str) or not filename.strip():
            raise CommandValidationError("Missing or invalid filename.")

        cleaned_name = filename.strip()
        if "/" in cleaned_name or "\\" in cleaned_name:
            raise CommandValidationError(
                "Filename must be a base filename, not a path."
            )
        if len(cleaned_name) > 255:
            raise CommandValidationError("Filename exceeds max length.")

        return cls(filename=cleaned_name)
