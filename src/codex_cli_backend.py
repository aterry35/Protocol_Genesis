import json
import os
import shlex
import subprocess
from typing import Any, Optional


class CodexCLIError(RuntimeError):
    """Raised when invoking Codex CLI fails."""


def build_codex_exec_command(prompt: str, *, model: Optional[str] = None) -> list[str]:
    codex_bin = (os.getenv("CODEX_CLI_BIN") or "codex").strip() or "codex"
    subcommand = (os.getenv("CODEX_CLI_SUBCOMMAND") or "exec").strip() or "exec"
    extra_args_raw = (os.getenv("CODEX_CLI_EXTRA_ARGS") or "").strip()
    quiet_enabled = (os.getenv("CODEX_CLI_QUIET", "1") or "1").strip().lower() not in {
        "0",
        "false",
        "no",
    }

    command = [codex_bin, subcommand]
    if quiet_enabled:
        command.append("--quiet")
    if model:
        command.extend(["-m", model])
    if extra_args_raw:
        command.extend(shlex.split(extra_args_raw))
    command.append(prompt)
    return command


def extract_codex_output_text(raw_stdout: str) -> str:
    text = (raw_stdout or "").strip()
    if not text:
        return ""

    payload = _try_parse_json(text)
    if payload is None:
        return text

    extracted = _extract_from_json_payload(payload)
    return extracted.strip() if extracted else text


def run_codex_exec(prompt: str, *, model: Optional[str] = None, cwd: Optional[str] = None) -> str:
    timeout_seconds = _parse_timeout_seconds(os.getenv("CODEX_CLI_TIMEOUT_SECONDS"))
    command = build_codex_exec_command(prompt, model=model)

    try:
        completed = _run_subprocess(command, cwd=cwd, timeout_seconds=timeout_seconds)
    except FileNotFoundError as error:
        raise CodexCLIError(
            "Codex CLI not found. Install it and run `codex login`, or set CODEX_CLI_BIN."
        ) from error
    except subprocess.TimeoutExpired as error:
        raise CodexCLIError(
            f"Codex CLI timed out after {timeout_seconds}s. Adjust CODEX_CLI_TIMEOUT_SECONDS if needed."
        ) from error
    except OSError as error:
        raise CodexCLIError(f"Failed to run Codex CLI: {error}") from error

    if completed.returncode != 0 and _should_retry_without_quiet(command, completed):
        retry_command = [part for part in command if part != "--quiet"]
        try:
            completed = _run_subprocess(retry_command, cwd=cwd, timeout_seconds=timeout_seconds)
        except FileNotFoundError as error:
            raise CodexCLIError(
                "Codex CLI not found. Install it and run `codex login`, or set CODEX_CLI_BIN."
            ) from error
        except subprocess.TimeoutExpired as error:
            raise CodexCLIError(
                f"Codex CLI timed out after {timeout_seconds}s. Adjust CODEX_CLI_TIMEOUT_SECONDS if needed."
            ) from error
        except OSError as error:
            raise CodexCLIError(f"Failed to run Codex CLI: {error}") from error

    stdout_text = (completed.stdout or "").strip()
    stderr_text = _safe_error_text(completed.stderr)

    if completed.returncode != 0:
        detail = stderr_text or stdout_text or f"exit code {completed.returncode}"
        raise CodexCLIError(f"Codex CLI request failed ({completed.returncode}): {detail}")

    result = extract_codex_output_text(stdout_text)
    if not result:
        raise CodexCLIError("Codex CLI returned no response text.")
    return result


def _run_subprocess(command: list[str], *, cwd: Optional[str], timeout_seconds: int):
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
        cwd=cwd,
        timeout=timeout_seconds,
    )


def _parse_timeout_seconds(raw: Optional[str]) -> int:
    default_timeout = 180
    if not raw:
        return default_timeout
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default_timeout
    return max(10, value)


def _safe_error_text(raw: Optional[str]) -> str:
    if not raw:
        return ""
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if not lines:
        return ""
    return " | ".join(lines[:3])[:600]


def _should_retry_without_quiet(command: list[str], completed: subprocess.CompletedProcess[str]) -> bool:
    if "--quiet" not in command:
        return False
    error_blob = "\n".join(
        part for part in ((completed.stderr or ""), (completed.stdout or "")) if part
    ).lower()
    return "unexpected argument '--quiet'" in error_blob or "argument '--quiet'" in error_blob


def _try_parse_json(text: str) -> Optional[Any]:
    if not text:
        return None
    if not (text.startswith("{") or text.startswith("[")):
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _extract_from_json_payload(payload: Any) -> Optional[str]:
    if isinstance(payload, dict):
        for key in ("output_text", "text", "message", "content", "final"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value

        messages = payload.get("messages")
        if isinstance(messages, list):
            text = _extract_from_messages(messages)
            if text:
                return text

        data = payload.get("data")
        if isinstance(data, list):
            text = _extract_from_messages(data)
            if text:
                return text

    if isinstance(payload, list):
        return _extract_from_messages(payload)

    return None


def _extract_from_messages(items: list[Any]) -> Optional[str]:
    for item in reversed(items):
        if isinstance(item, str) and item.strip():
            return item
        if not isinstance(item, dict):
            continue

        content = item.get("content")
        if isinstance(content, str) and content.strip():
            return content
        if isinstance(content, list):
            parts = []
            for part in content:
                if isinstance(part, dict):
                    part_text = part.get("text") or part.get("content")
                    if isinstance(part_text, str) and part_text.strip():
                        parts.append(part_text.strip())
                elif isinstance(part, str) and part.strip():
                    parts.append(part.strip())
            if parts:
                return "\n".join(parts)

        for key in ("text", "output_text", "message"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                return value

        nested = item.get("message")
        if isinstance(nested, dict):
            nested_content = nested.get("content")
            if isinstance(nested_content, str) and nested_content.strip():
                return nested_content

    return None
