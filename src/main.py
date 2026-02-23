import asyncio
import json
import logging
import os
import shutil
import tempfile
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from command_models import (
    CommandValidationError,
    CoordinatorCommand,
    SysadminFindFileCommand,
    extract_json_payload,
)
from config_manager import ConfigManager
from constants import (
    CHAT_HISTORY_MAX_BYTES,
    FILE_SEND_CONFIRM_TTL_SECONDS,
    MAX_MEMORY_ITEMS_PER_LIST,
    MEMORY_SCHEMA_VERSION,
    ROLLING_SUMMARY_MAX_CHARS,
    SHADOW_INPUT_MAX_CHARS,
    SHADOW_LOOP_INTERVAL_SECONDS,
)
from file_tools import FileTools
from google_client import GoogleClient
from llm_engine import LLMClient

# Configuration
src_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(src_dir)

roles_dir = os.path.join(project_root, "roles")
memory_dir = os.path.join(project_root, "memory")
logs_dir = os.path.join(project_root, "logs")
chat_history_file = os.path.join(logs_dir, "chat_history.txt")
file_audit_file = os.path.join(logs_dir, "file_access_audit.log")
session_file = os.path.join(memory_dir, "session.json")
shadow_state_file = os.path.join(memory_dir, "shadow_state.json")
user_memory_file = os.path.join(memory_dir, "user_psychology.json")

logger = logging.getLogger(__name__)

# Logging Setup
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)


class AgentSystem:
    def __init__(self, provider: str, api_key: str, model: str):
        self.llm = LLMClient(provider=provider, api_key=api_key, model=model)

        credentials_path = os.path.join(src_dir, "credentials.json")
        token_path = os.path.join(src_dir, "token.json")
        self.google = GoogleClient(
            credentials_path=credentials_path,
            token_path=token_path,
        )

        self.file_tools = FileTools(
            allowed_roots=self._load_allowed_file_roots(project_root)
        )
        self.pending_file_confirmations: Dict[int, Dict[str, Any]] = {}

        self.ensure_directories()
        self.load_session()
        self.load_shadow_state()
        self._ensure_user_memory_initialized()
        self.dev_agent = self._init_dev_agent()

    def _init_dev_agent(self):
        try:
            from core.dev_agent import DevAgentService
        except Exception as error:
            logger.warning("Dev Agent unavailable: %s", error)
            return None

        try:
            return DevAgentService(
                repo_root=project_root,
                llm_generate=self.llm.generate_response,
                role_loader=self.load_role,
            )
        except Exception as error:
            logger.error("Failed to initialize Dev Agent: %s", error)
            return None

    def _load_allowed_file_roots(self, fallback_root: str) -> List[str]:
        env_value = os.getenv("GENISIS_ALLOWED_ROOTS", "").strip()
        if env_value:
            roots = [p.strip() for p in env_value.split(",") if p.strip()]
            return [os.path.abspath(os.path.expanduser(p)) for p in roots]

        home = os.path.expanduser("~")
        default_roots = [
            os.path.join(home, "Documents"),
            os.path.join(home, "Downloads"),
            os.path.join(home, "Desktop"),
            fallback_root,
        ]
        return [p for p in default_roots if os.path.isdir(p)]

    def ensure_directories(self):
        """Ensure necessary directories exist."""
        for path in [roles_dir, memory_dir, logs_dir]:
            os.makedirs(path, exist_ok=True)

    def _utc_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def _atomic_write_json(self, path: str, payload: Dict[str, Any]):
        directory = os.path.dirname(path)
        os.makedirs(directory, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=directory, delete=False
        ) as tmp_file:
            json.dump(payload, tmp_file, indent=2)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
            temp_path = tmp_file.name
        os.replace(temp_path, path)

    def _safe_read_json(self, path: str, default: Dict[str, Any]) -> Dict[str, Any]:
        if not os.path.exists(path):
            return default
        try:
            with open(path, "r", encoding="utf-8") as file_obj:
                parsed = json.load(file_obj)
            if isinstance(parsed, dict):
                return parsed
        except (OSError, json.JSONDecodeError):
            pass
        return default

    def load_role(self, role_name: str) -> str:
        """Load role definition from markdown file."""
        normalized_role = self._normalize_agent_name(role_name.lower().replace(" ", "_"))
        try:
            with open(
                os.path.join(roles_dir, f"{normalized_role}.md"), "r", encoding="utf-8"
            ) as file_obj:
                return file_obj.read()
        except FileNotFoundError:
            return f"Error: Role {normalized_role} not found."

    def _normalize_agent_name(self, agent_name: str) -> str:
        aliases = {
            "the_shadow": "shadow",
            "cyber": "sysadmin",
            "alfred": "concierge",
            "nexus": "coordinator",
        }
        return aliases.get(agent_name, agent_name)

    def _rotate_chat_history_if_needed(self):
        if not os.path.exists(chat_history_file):
            return

        try:
            if os.path.getsize(chat_history_file) <= CHAT_HISTORY_MAX_BYTES:
                return
        except OSError:
            return

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        archive_path = os.path.join(logs_dir, f"chat_history.{timestamp}.log")
        try:
            os.replace(chat_history_file, archive_path)
            with open(chat_history_file, "w", encoding="utf-8"):
                pass
            self.shadow_state["last_processed_offset"] = 0
            self.save_shadow_state()
            logger.info("Chat history rotated to %s", archive_path)
        except OSError as error:
            logger.error("Failed to rotate chat history: %s", error)

    def log_message(self, sender: str, message: str):
        """Append message to chat history."""
        timestamp = self._utc_iso()
        with open(chat_history_file, "a", encoding="utf-8") as file_obj:
            file_obj.write(f"[{timestamp}] {sender}: {message}\n")
        self._rotate_chat_history_if_needed()

    def read_chat_history_delta(self) -> Tuple[str, int]:
        """Read only unprocessed chat history to limit Shadow prompt size."""
        if not os.path.exists(chat_history_file):
            return "", 0

        try:
            current_size = os.path.getsize(chat_history_file)
            last_offset = int(self.shadow_state.get("last_processed_offset", 0))
            if last_offset > current_size:
                last_offset = 0

            with open(chat_history_file, "r", encoding="utf-8", errors="replace") as f:
                f.seek(last_offset)
                delta = f.read()
                new_offset = f.tell()

            if not delta:
                return "", new_offset
            if len(delta) > SHADOW_INPUT_MAX_CHARS:
                delta = delta[-SHADOW_INPUT_MAX_CHARS:]
            return delta, new_offset
        except OSError as error:
            logger.error("Failed reading chat history delta: %s", error)
            return "", int(self.shadow_state.get("last_processed_offset", 0))

    def load_session(self):
        """Load session data (chat_id) from file."""
        self.session = self._safe_read_json(session_file, {})

    def save_session(self):
        """Save session data to file."""
        self._atomic_write_json(session_file, self.session)

    def load_shadow_state(self):
        default_state = {
            "last_processed_offset": 0,
            "rolling_summary": "",
            "updated_at": self._utc_iso(),
        }
        self.shadow_state = self._safe_read_json(shadow_state_file, default_state)

        if "last_processed_offset" not in self.shadow_state:
            self.shadow_state["last_processed_offset"] = 0
        if "rolling_summary" not in self.shadow_state:
            self.shadow_state["rolling_summary"] = ""

    def save_shadow_state(self):
        self.shadow_state["updated_at"] = self._utc_iso()
        self._atomic_write_json(shadow_state_file, self.shadow_state)

    def _default_user_memory(self) -> Dict[str, Any]:
        return {
            "version": MEMORY_SCHEMA_VERSION,
            "updated_at": self._utc_iso(),
            "preferences": [],
            "facts": [],
            "notes": [],
        }

    def _normalize_memory_payload(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        normalized = self._default_user_memory()

        def _clean_list(values: Any) -> List[str]:
            if not isinstance(values, list):
                return []
            output = []
            for value in values:
                if isinstance(value, str):
                    cleaned = value.strip()
                    if cleaned:
                        output.append(cleaned)
            return output[:MAX_MEMORY_ITEMS_PER_LIST]

        if isinstance(payload.get("preferences"), list):
            normalized["preferences"] = _clean_list(payload.get("preferences"))

        if isinstance(payload.get("facts"), list):
            normalized["facts"] = _clean_list(payload.get("facts"))

        if isinstance(payload.get("notes"), list):
            normalized["notes"] = _clean_list(payload.get("notes"))

        if isinstance(payload.get("version"), int):
            normalized["version"] = payload["version"]

        if isinstance(payload.get("updated_at"), str):
            normalized["updated_at"] = payload["updated_at"]

        return normalized

    def load_user_memory(self) -> Dict[str, Any]:
        payload = self._safe_read_json(user_memory_file, self._default_user_memory())
        return self._normalize_memory_payload(payload)

    def _ensure_user_memory_initialized(self):
        memory_payload = self.load_user_memory()
        self.save_user_memory(memory_payload)

    def save_user_memory(self, payload: Dict[str, Any]):
        normalized = self._normalize_memory_payload(payload)
        normalized["version"] = MEMORY_SCHEMA_VERSION
        normalized["updated_at"] = self._utc_iso()

        backup_path = f"{user_memory_file}.bak"
        if os.path.exists(user_memory_file):
            shutil.copy2(user_memory_file, backup_path)

        try:
            self._atomic_write_json(user_memory_file, normalized)
        except Exception:
            if os.path.exists(backup_path):
                shutil.copy2(backup_path, user_memory_file)
            raise

    def _extend_unique(self, target: List[str], additions: List[str]) -> bool:
        changed = False
        for item in additions:
            if item not in target:
                target.append(item)
                changed = True
        if len(target) > MAX_MEMORY_ITEMS_PER_LIST:
            del target[:-MAX_MEMORY_ITEMS_PER_LIST]
            changed = True
        return changed

    def _update_rolling_summary(self, delta_text: str):
        if not delta_text:
            return
        combined = f"{self.shadow_state.get('rolling_summary', '')}\n{delta_text}".strip()
        if len(combined) > ROLLING_SUMMARY_MAX_CHARS:
            combined = combined[-ROLLING_SUMMARY_MAX_CHARS:]
        self.shadow_state["rolling_summary"] = combined

    def _parse_coordinator_command(self, raw_response: str) -> CoordinatorCommand:
        payload = extract_json_payload(raw_response)
        if isinstance(payload.get("delegate_to"), str):
            payload["delegate_to"] = self._normalize_agent_name(
                payload["delegate_to"].lower().replace(" ", "_").strip()
            )
        return CoordinatorCommand.from_payload(payload)

    def _parse_sysadmin_command(
        self, raw_response: str
    ) -> Optional[SysadminFindFileCommand]:
        try:
            payload = extract_json_payload(raw_response)
            return SysadminFindFileCommand.from_payload(payload)
        except (CommandValidationError, json.JSONDecodeError, TypeError, ValueError):
            return None

    def _parse_shadow_update(self, raw_response: str) -> Dict[str, Any]:
        default = {
            "status": "NO_UPDATE",
            "preferences_to_add": [],
            "facts_to_add": [],
            "notes_to_add": [],
            "urgent_actions": [],
        }

        if "NO_UPDATE" in raw_response and "{" not in raw_response:
            return default

        try:
            payload = extract_json_payload(raw_response)
        except (json.JSONDecodeError, TypeError, ValueError):
            logger.warning("Shadow returned non-JSON update. Ignoring update payload.")
            return default

        status = str(payload.get("status", "NO_UPDATE")).upper().strip()
        if status not in {"NO_UPDATE", "UPDATE"}:
            status = "NO_UPDATE"

        def _as_string_list(values: Any) -> List[str]:
            if not isinstance(values, list):
                return []
            output = []
            for value in values:
                if isinstance(value, str):
                    cleaned = value.strip()
                    if cleaned:
                        output.append(cleaned)
            return output

        return {
            "status": status,
            "preferences_to_add": _as_string_list(payload.get("preferences_to_add")),
            "facts_to_add": _as_string_list(payload.get("facts_to_add")),
            "notes_to_add": _as_string_list(payload.get("notes_to_add")),
            "urgent_actions": _as_string_list(payload.get("urgent_actions")),
        }

    def _apply_shadow_update(self, update_payload: Dict[str, Any]) -> bool:
        if update_payload.get("status") != "UPDATE":
            return False

        memory_payload = self.load_user_memory()
        changed = False
        changed |= self._extend_unique(
            memory_payload["preferences"], update_payload.get("preferences_to_add", [])
        )
        changed |= self._extend_unique(
            memory_payload["facts"], update_payload.get("facts_to_add", [])
        )
        changed |= self._extend_unique(
            memory_payload["notes"], update_payload.get("notes_to_add", [])
        )

        if not changed:
            return False

        self.save_user_memory(memory_payload)
        return True

    def _resolve_target_agent(self, command: CoordinatorCommand):
        """Parses and normalizes the target agent from the coordinator command."""
        target_agent = self._normalize_agent_name(
            command.delegate_to.lower().replace(" ", "_").strip()
        )
        args = command.args

        # Safety Override: reroute file commands mistakenly sent to Shadow
        if target_agent == "shadow" and any(
            keyword in args.lower()
            for keyword in ["find", "search", "locate", "file", "retrieve", "send"]
        ):
            logger.info("Rerouting file command from Shadow to Sysadmin: %s", args)
            target_agent = "sysadmin"

        return target_agent, args

    def _cleanup_expired_confirmations(self):
        now = time.time()
        expired_chat_ids = [
            chat_id
            for chat_id, payload in self.pending_file_confirmations.items()
            if payload.get("expires_at", 0) < now
        ]
        for chat_id in expired_chat_ids:
            self.pending_file_confirmations.pop(chat_id, None)

    def _audit_file_event(
        self,
        *,
        chat_id: int,
        requested_filename: str,
        path: str,
        status: str,
        error: str = "",
    ):
        event = {
            "timestamp": self._utc_iso(),
            "chat_id": chat_id,
            "requested_filename": requested_filename,
            "path": path,
            "status": status,
            "error": error,
        }
        with open(file_audit_file, "a", encoding="utf-8") as file_obj:
            file_obj.write(json.dumps(event) + "\n")

    async def _handle_file_confirmation(
        self,
        chat_id: int,
        user_message: str,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> bool:
        pending = self.pending_file_confirmations.get(chat_id)
        if not pending:
            return False

        trimmed = user_message.strip()
        upper = trimmed.upper()

        if upper == "CANCEL":
            self.pending_file_confirmations.pop(chat_id, None)
            await context.bot.send_message(
                chat_id=chat_id, text="File send cancelled for safety."
            )
            return True

        if not upper.startswith("CONFIRM"):
            return False

        if pending.get("expires_at", 0) < time.time():
            self.pending_file_confirmations.pop(chat_id, None)
            await context.bot.send_message(
                chat_id=chat_id, text="Confirmation expired. Please request the file again."
            )
            return True

        files = pending.get("files", [])
        requested_filename = pending.get("requested_filename", "")

        parts = trimmed.split()
        selected_indices: List[int] = []
        if len(parts) == 1:
            selected_indices = [0]
        elif parts[1].upper() == "ALL":
            selected_indices = list(range(len(files)))
        else:
            try:
                one_based = int(parts[1])
                selected_index = one_based - 1
                if selected_index < 0 or selected_index >= len(files):
                    raise ValueError("Index out of bounds")
                selected_indices = [selected_index]
            except ValueError:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text="Invalid confirm command. Use `CONFIRM`, `CONFIRM 1`, or `CONFIRM ALL`.",
                )
                return True

        sent_count = 0
        for idx in selected_indices:
            path = files[idx]
            if not self.file_tools.is_path_allowed(path):
                self._audit_file_event(
                    chat_id=chat_id,
                    requested_filename=requested_filename,
                    path=path,
                    status="blocked",
                    error="Path outside allowed roots",
                )
                await context.bot.send_message(
                    chat_id=chat_id, text=f"Blocked by safety policy: {path}"
                )
                continue

            try:
                with open(path, "rb") as file_obj:
                    await context.bot.send_document(chat_id=chat_id, document=file_obj)
                sent_count += 1
                self._audit_file_event(
                    chat_id=chat_id,
                    requested_filename=requested_filename,
                    path=path,
                    status="sent",
                )
            except OSError as error:
                self._audit_file_event(
                    chat_id=chat_id,
                    requested_filename=requested_filename,
                    path=path,
                    status="failed",
                    error=str(error),
                )
                await context.bot.send_message(
                    chat_id=chat_id, text=f"Error sending {path}: {error}"
                )

        self.pending_file_confirmations.pop(chat_id, None)
        await context.bot.send_message(
            chat_id=chat_id, text=f"File confirmation complete. Sent {sent_count} file(s)."
        )
        return True

    async def handle_dev_command(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ):
        if not update.effective_chat or not update.message:
            return

        chat_id = update.effective_chat.id
        user_id = update.effective_user.id if update.effective_user else None
        self.session["chat_id"] = chat_id
        self.save_session()

        if self.dev_agent is None:
            await context.bot.send_message(
                chat_id=chat_id,
                text="Dev Agent is unavailable in this runtime build.",
            )
            return

        raw_text = update.message.text or "/dev"
        response_text = await asyncio.to_thread(
            self.dev_agent.handle_dev_command,
            chat_id=chat_id,
            user_id=user_id,
            raw_command_text=raw_text,
        )
        await context.bot.send_message(chat_id=chat_id, text=response_text)

    async def handle_message(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ):
        if not update.effective_chat or not update.message or not update.message.text:
            return

        self._cleanup_expired_confirmations()

        chat_id = update.effective_chat.id
        self.session["chat_id"] = chat_id
        self.save_session()

        user_message = update.message.text.strip()
        if self.dev_agent is not None:
            user_id = update.effective_user.id if update.effective_user else None
            dev_confirmation_response = await asyncio.to_thread(
                self.dev_agent.handle_plain_confirmation,
                chat_id=chat_id,
                user_id=user_id,
                text=user_message,
            )
            if dev_confirmation_response:
                await context.bot.send_message(chat_id=chat_id, text=dev_confirmation_response)
                return

        if await self._handle_file_confirmation(chat_id, user_message, context):
            return

        self.log_message("User", user_message)
        request_start = time.perf_counter()
        target_agent = "unknown"

        # Step 1: Coordinator (Nexus)
        coordinator_role = self.load_role("coordinator")
        coordinator_prompt = (
            f"{coordinator_role}\n\n"
            f"User Message: {user_message}\n\n"
            "Output JSON ONLY: "
            '{"delegate_to": "sysadmin|concierge|shadow", "args": "..."}'
        )

        try:
            coordinator_response_raw = await asyncio.to_thread(
                self.llm.generate_response, coordinator_prompt, user_message
            )
            command = self._parse_coordinator_command(coordinator_response_raw)
            target_agent, args = self._resolve_target_agent(command)
            logger.info("Coordinator delegated to: %s with args: %s", target_agent, args)
        except (CommandValidationError, json.JSONDecodeError, ValueError) as error:
            logger.error("Coordinator parse error: %s", error)
            await context.bot.send_message(
                chat_id=chat_id,
                text="System Error: Coordinator failed to route request.",
            )
            return
        except Exception as error:
            logger.error("Coordinator failure: %s", error)
            await context.bot.send_message(
                chat_id=chat_id, text="System Error: Internal failure while routing."
            )
            return

        # Step 2: Delegate to Agent
        agent_role = self.load_role(target_agent)
        if "Error: Role" in agent_role:
            final_response = f"System Error: Could not load agent {target_agent}."
            await context.bot.send_message(chat_id=chat_id, text=final_response)
            return

        # Prepare System Context with Time
        system_context = (
            f"Current System Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"Day of Week: {datetime.now().strftime('%A')}\n"
            f"{agent_role}"
        )
        
        final_response = await asyncio.to_thread(self.llm.generate_response, system_context, args)

        # Check for Sysadmin command payload
        # Check for Sysadmin Command
        if target_agent == "sysadmin":
            try:
                # Cleanup potential markdown
                clean_resp = final_response.strip()
                if clean_resp.startswith("```json"):
                    clean_resp = clean_resp[7:-3].strip()
                elif clean_resp.startswith("```"):
                    clean_resp = clean_resp[3:-3].strip()
                
                if clean_resp.startswith("{"):
                    cmd = json.loads(clean_resp)
                    if cmd.get("action") == "find_file":
                        filename = cmd.get("filename")
                        await context.bot.send_message(chat_id=chat_id, text=f"🔍 Searching for '{filename}'...")
                        
                        found_files = await asyncio.to_thread(self.file_tools.find_file, filename)
                        if found_files:
                            await context.bot.send_message(chat_id=chat_id, text=f"✅ Found {len(found_files)} matches. Sending...")
                            for path in found_files:
                                try:
                                    with open(path, "rb") as f:
                                        await context.bot.send_document(chat_id=chat_id, document=f)
                                except Exception as e:
                                    logger.error(f"Failed to send file {path}: {e}")
                                    await context.bot.send_message(chat_id=chat_id, text=f"Error sending {path}: {e}")
                            return # Stop here, don't send the JSON text
                        else:
                            final_response = f"❌ I could not find '{filename}' in your home directory."
            except json.JSONDecodeError:
                pass # Not JSON, just normal text
            except Exception as e:
                 logger.error(f"Sysadmin Action Error: {e}")
                 final_response = f"Error executing sysadmin command: {e}"

        # Check for Concierge Command (Calendar)
        if target_agent == "concierge":
            try:
                # Cleanup potential markdown
                clean_resp = final_response.strip()
                if clean_resp.startswith("```json"):
                    clean_resp = clean_resp[7:-3].strip()
                elif clean_resp.startswith("```"):
                    clean_resp = clean_resp[3:-3].strip()
                
                if clean_resp.startswith("{"):
                    cmd = json.loads(clean_resp)
                    if cmd.get("action") == "create_event":
                        summary = cmd.get("summary")
                        start_time = cmd.get("start_time")
                        await context.bot.send_message(chat_id=chat_id, text=f"📅 Scheduling '{summary}'...")
                        
                        result = self.google.create_event(summary, start_time)
                        final_response = f"Done: {result}"
            except json.JSONDecodeError:
                pass
            except Exception as e:
                logger.error(f"Concierge Action Error: {e}")
                final_response = f"Error executing concierge command: {e}"

        self.log_message(target_agent.capitalize(), final_response)
        await context.bot.send_message(chat_id=chat_id, text=final_response)

        duration_ms = int((time.perf_counter() - request_start) * 1000)
        logger.info(
            "request_metrics chat_id=%s target_agent=%s duration_ms=%s usage=%s",
            chat_id,
            target_agent,
            duration_ms,
            self.llm.get_last_usage(),
        )

    async def send_startup_message(self, application):
        """Sends a proactive welcome message on startup."""
        chat_id = self.session.get("chat_id")
        if not chat_id:
            logger.info("No chat_id found. Waiting for first user interaction.")
            return

        logger.info("Sending startup message to chat_id: %s", chat_id)
        coordinator_role = self.load_role("coordinator")
        prompt = (
            f"{coordinator_role}\n\n"
            "System Context: The system has just restarted/booted up.\n"
            "Task: Generate a short, 1-sentence proactive greeting to the user. "
            "If there were previous file searches, ask if they want to resume. "
            "Be helpful and concise. Do NOT output JSON."
        )

        try:
            greeting = await asyncio.to_thread(
                self.llm.generate_response, prompt, "System Startup"
            )
            await application.bot.send_message(chat_id=chat_id, text=greeting)
        except Exception as error:
            logger.error("Failed to send startup message: %s", error)

    def shadow_loop(self):
        """Background thread for Shadow agent."""
        logger.info("Shadow agent started.")
        while True:
            time.sleep(SHADOW_LOOP_INTERVAL_SECONDS)
            try:
                delta_history, new_offset = self.read_chat_history_delta()
                if not delta_history:
                    continue

                self.shadow_state["last_processed_offset"] = new_offset

                calendar_events = self.google.get_upcoming_events()
                unread_emails = self.google.get_unread_emails()
                rolling_summary = self.shadow_state.get("rolling_summary", "")

                shadow_role = self.load_role("shadow")
                shadow_prompt = (
                    f"{shadow_role}\n\n"
                    f"Rolling Summary (old context):\n{rolling_summary}\n\n"
                    f"New Chat Delta:\n{delta_history}\n\n"
                    f"Calendar Events:\n{calendar_events}\n\n"
                    f"Unread Emails:\n{unread_emails}\n\n"
                    "Return JSON ONLY with this schema:\n"
                    "{\n"
                    '  "status": "NO_UPDATE|UPDATE",\n'
                    '  "preferences_to_add": ["..."],\n'
                    '  "facts_to_add": ["..."],\n'
                    '  "notes_to_add": ["..."],\n'
                    '  "urgent_actions": ["..."]\n'
                    "}\n"
                    "If there is no update, return: {\"status\":\"NO_UPDATE\"}."
                )

                analysis = self.llm.generate_response(
                    shadow_prompt, "Analyze latest interactions and return JSON"
                )
                update_payload = self._parse_shadow_update(analysis)

                changed = self._apply_shadow_update(update_payload)
                if changed:
                    logger.info("Shadow persisted memory updates.")

                if update_payload.get("urgent_actions"):
                    logger.info("Shadow urgent actions: %s", update_payload["urgent_actions"])

                self._update_rolling_summary(delta_history)
                self.save_shadow_state()
            except Exception as error:
                logger.error("Shadow loop error: %s", error)


def run_main():
    config_manager = ConfigManager()
    config = config_manager.run_setup()

    provider = config["provider"]
    api_key = config["api_key"]
    auth_profile = config.get("auth_profile")
    model_name = config["model"]
    telegram_token = config["telegram_token"]

    provider_env_api_key = None
    if provider == "gemini":
        provider_env_api_key = os.getenv("GOOGLE_API_KEY")
    elif provider == "openai":
        provider_env_api_key = os.getenv("OPENAI_API_KEY")
    elif provider == "anthropic":
        provider_env_api_key = os.getenv("ANTHROPIC_API_KEY")

    has_llm_auth = bool(api_key) or bool(auth_profile) or bool(provider_env_api_key)
    if provider == "codex-cli":
        codex_bin = (os.getenv("CODEX_CLI_BIN") or "codex").strip() or "codex"
        has_llm_auth = bool(shutil.which(codex_bin))
    if not telegram_token or not has_llm_auth:
        if provider == "codex-cli":
            print(
                "Error: Missing configuration. Ensure TELEGRAM_BOT_TOKEN is set and Codex CLI "
                "is installed and authenticated (`codex login`)."
            )
        else:
            print("Error: Missing configuration. Please run again and provide valid keys.")
        raise SystemExit(1)

    system = AgentSystem(provider=provider, api_key=api_key, model=model_name)

    shadow_thread = threading.Thread(target=system.shadow_loop, daemon=True)
    shadow_thread.start()

    application = (
        ApplicationBuilder()
        .token(telegram_token)
        .post_init(system.send_startup_message)
        .build()
    )

    dev_handler = CommandHandler("dev", system.handle_dev_command)
    application.add_handler(dev_handler)

    echo_handler = MessageHandler(filters.TEXT & (~filters.COMMAND), system.handle_message)
    application.add_handler(echo_handler)

    print(f"System Online ({provider.upper()} - {model_name}). Listening for messages...")
    application.run_polling()


if __name__ == "__main__":
    run_main()
