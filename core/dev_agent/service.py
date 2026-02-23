from __future__ import annotations

import json
import os
import re
import secrets
import textwrap
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from .audit import DevAgentAuditLog
from .diffing import (
    DEFAULT_STAGING_ROOTS,
    StagingWorkspaceError,
    apply_structured_edits_to_staging,
    generate_unified_diff_between_trees,
    prepare_staging_workspace,
)
from .models import DEV_AGENT_STATE_VERSION, DevAgentResponse, FileOp
from .patching import PatchError, PatchManager
from .toolbox import DevAgentToolbox

try:
    from core.observability import get_observability_store
except Exception:  # pragma: no cover - optional safety path
    get_observability_store = None  # type: ignore[assignment]


LLMGenerateFn = Callable[[str, str], str]
RoleLoaderFn = Callable[[str], str]


class DevAgentService:
    """
    Safe development assistant for Genesis backbone work.

    Safety model:
    - Can create/modify files under core/ directly only through explicit `/dev apply` patch flow.
    - Never executes arbitrary shell commands (toolbox whitelist only).
    - Requires extra explicit confirmation (`APPLY <patch_id>`) for patches touching files outside core/.
    """

    def __init__(
        self,
        *,
        repo_root: str,
        llm_generate: Optional[LLMGenerateFn] = None,
        role_loader: Optional[RoleLoaderFn] = None,
    ):
        self.repo_root = os.path.abspath(repo_root)
        self.core_root = os.path.join(self.repo_root, "core")
        self.toolbox = DevAgentToolbox(repo_root=self.repo_root)
        self.audit = DevAgentAuditLog(core_root=self.core_root)
        self.observability = get_observability_store() if callable(get_observability_store) else None
        self.state_path = os.path.join(self.core_root, ".state", "dev_agent_state.json")
        self.llm_generate = llm_generate
        self.role_loader = role_loader
        os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
        self.state = self._load_state()

    def handle_dev_command(
        self,
        *,
        chat_id: Optional[int],
        user_id: Optional[int],
        raw_command_text: str,
    ) -> str:
        text = (raw_command_text or "").strip()
        if text.startswith("/dev"):
            text = text[4:].strip()

        if not text:
            return self._help_text()

        subcommand, _, remainder = text.partition(" ")
        subcommand = subcommand.strip().lower()
        arg = remainder.strip()

        try:
            if subcommand == "status":
                response = self.cmd_status(chat_id=chat_id, user_id=user_id)
            elif subcommand == "plan":
                response = self.cmd_plan(task=arg, chat_id=chat_id, user_id=user_id)
            elif subcommand == "patch":
                response = self.cmd_patch(task=arg, chat_id=chat_id, user_id=user_id)
            elif subcommand == "diff":
                response = self.cmd_diff(patch_id=arg, chat_id=chat_id, user_id=user_id)
            elif subcommand == "test":
                response = self.cmd_test(chat_id=chat_id, user_id=user_id)
            elif subcommand == "apply":
                response = self.cmd_apply(patch_id=arg, chat_id=chat_id, user_id=user_id)
            elif subcommand == "submit":
                response = self.cmd_apply(patch_id=arg, chat_id=chat_id, user_id=user_id)
            elif subcommand == "abort":
                response = self.cmd_abort(patch_id=arg, chat_id=chat_id, user_id=user_id)
            else:
                response = self._help_text(prefix=f"Unknown /dev command: {subcommand}")
        except Exception as error:
            self.audit.log(
                chat_id=chat_id,
                user_id=user_id,
                action_type="command_error",
                result="error",
                details=f"{type(error).__name__}: {error}",
            )
            return f"Dev Agent error: {error}"

        self._save_state()
        return response

    def handle_plain_confirmation(
        self,
        *,
        chat_id: Optional[int],
        user_id: Optional[int],
        text: str,
    ) -> Optional[str]:
        if chat_id is None:
            return None
        normalized = (text or "").strip()
        if not normalized:
            return None

        upper = normalized.upper()
        pending = self.state.get("pending_apply_confirmations", {}).get(str(chat_id))
        if not pending:
            return None

        expected_patch = pending.get("patch_id")
        if upper == f"ABORT {expected_patch}".upper():
            return self._abort_pending_confirmation(chat_id=chat_id, user_id=user_id, patch_id=expected_patch)
        if upper == f"APPLY {expected_patch}".upper():
            return self._apply_with_confirmation(chat_id=chat_id, user_id=user_id, patch_id=expected_patch)
        return None

    def cmd_status(self, *, chat_id: Optional[int], user_id: Optional[int]) -> str:
        self.audit.log(chat_id=chat_id, user_id=user_id, action_type="status", result="ok")
        lines = ["Dev Agent Status"]
        last_plan = self.state.get("last_plan")
        if last_plan:
            lines.append(f"- Last plan task: {last_plan.get('task', '(unknown)')}")
            lines.append(f"- Last plan at: {last_plan.get('timestamp', '(unknown)')}")
        else:
            lines.append("- Last plan: none")

        queue = self.state.get("patch_queue", [])
        if not queue:
            lines.append("- Patch queue: empty")
        else:
            lines.append("- Patch queue (latest first):")
            for item in queue[-5:][::-1]:
                tests_success = item.get("tests_success")
                tests_label = "tests=?" if tests_success is None else ("tests=PASS" if tests_success else "tests=FAIL")
                lines.append(
                    f"  - {item.get('patch_id')} [{item.get('status')}] files={len(item.get('affected_files') or [])} {tests_label}"
                )

        pending = self.state.get("pending_apply_confirmations", {})
        if pending:
            lines.append("- Pending APPLY confirmations:")
            for chat_key, payload in pending.items():
                lines.append(f"  - chat {chat_key}: {payload.get('patch_id')}")
        else:
            lines.append("- Pending APPLY confirmations: none")
        return "\n".join(lines)

    def cmd_plan(self, *, task: str, chat_id: Optional[int], user_id: Optional[int]) -> str:
        task = task.strip()
        if not task:
            return "Usage: /dev plan <task description>"

        plan_text = self._generate_plan_text(task)
        self.state["last_plan"] = {
            "task": task,
            "plan_text": plan_text,
            "timestamp": self._utc_iso(),
        }
        self.audit.log(
            chat_id=chat_id,
            user_id=user_id,
            action_type="plan",
            result="ok",
            details=task,
        )
        return (
            "Dev Agent Plan\n"
            f"Task: {task}\n\n"
            f"{plan_text}\n\n"
            "Next: send `/dev patch <task>` to generate a patch proposal."
        )

    def cmd_patch(self, *, task: str, chat_id: Optional[int], user_id: Optional[int]) -> str:
        task = task.strip()
        if not task:
            return "Usage: /dev patch <task description>"

        patch_id = self._new_patch_id()
        self._obs_log(
            event_type="dev_patch_started",
            status="start",
            patch_id=patch_id,
            chat_id=chat_id,
            user_id=user_id,
            prompt_text=task,
        )
        workspace_root = os.path.join(self.core_root, ".state", "workspaces", patch_id)
        derived_targets = self.derive_target_paths_from_task(task)
        if not derived_targets:
            return (
                "Dev Agent patch generation failed before edit planning.\n"
                f"patch_id: {patch_id}\n"
                "Could not infer target files or modules from the task.\n"
                "Please include at least one explicit path (for example `core/dev_agent/README.md`)."
            )
        normalized_targets = self._normalize_derived_targets(derived_targets)
        deterministic_template_mode = self._deterministic_template_mode_for_task(
            task=task,
            derived_targets=normalized_targets,
        )
        if deterministic_template_mode:
            plan_text = self._fallback_plan(task)
        else:
            plan_text = self._generate_plan_text(task)

        generation_mode = "unknown"
        generation_notes: List[str] = []
        structured_diag: Dict[str, Any] = {
            "json_extraction_succeeded": False,
            "schema_detected": "unknown",
            "normalized_ops_count": 0,
            "derived_targets": derived_targets,
            "fallback_used": False,
            "fallback_file_targets": [],
            "retry_used": False,
            "errors": [],
        }
        try:
            staging = prepare_staging_workspace(
                repo_root=self.repo_root,
                workspace_root=workspace_root,
                include_roots=DEFAULT_STAGING_ROOTS,
            )
        except Exception as error:
            self._set_patch_status(patch_id, "failed")
            self.audit.log(
                chat_id=chat_id,
                user_id=user_id,
                action_type="patch_generate",
                patch_id=patch_id,
                result="error",
                details=f"staging workspace init failed: {error}",
            )
            return f"Dev Agent patch generation failed (workspace init): {error}"

        patch_text = ""
        if deterministic_template_mode:
            structured_diag["fallback_used"] = True
            structured_diag["derived_targets"] = list(derived_targets)
            structured_diag["errors"].append(
                f"structured_skipped_for_deterministic_template: {deterministic_template_mode}"
            )
            try:
                fallback_result = self._apply_deterministic_fallback_to_staging(
                    task=task,
                    patch_id=patch_id,
                    staging_root=staging.staging_root,
                    derived_targets=derived_targets,
                )
                structured_diag["normalized_ops_count"] = int(fallback_result.get("normalized_ops_count", 0))
                structured_diag["fallback_file_targets"] = list(fallback_result.get("file_targets", []))
                generation_mode = str(fallback_result.get("mode") or "deterministic-fallback")
                generation_notes.append(
                    "Skipped LLM structured-edit generation for deterministic template task."
                )
                for note in fallback_result.get("notes", []):
                    generation_notes.append(str(note))
            except Exception as deterministic_error:
                self._set_patch_status(patch_id, "failed")
                self.audit.log(
                    chat_id=chat_id,
                    user_id=user_id,
                    action_type="patch_generate",
                    patch_id=patch_id,
                    result="error",
                    details=f"deterministic template fallback failed: {deterministic_error}",
                )
                return (
                    "Dev Agent patch generation failed.\n"
                    f"patch_id: {patch_id}\n"
                    f"Deterministic template fallback error: {deterministic_error}\n"
                    + self._format_patch_failure_diagnostics(structured_diag)
                    + "\n"
                    "No patch file was created."
                )
        else:
            try:
                ops, structured_diag = self._generate_structured_edit_ops_with_retry(
                    task=task,
                    patch_id=patch_id,
                    plan_text=plan_text,
                    target_paths=derived_targets,
                )
                apply_structured_edits_to_staging(
                    staging_root=staging.staging_root,
                    edit_plan=self._ops_to_edit_plan_payload(ops),
                    allowed_roots=DEFAULT_STAGING_ROOTS,
                )
                generation_mode = "structured-edits"
                generation_notes.append(
                    f"Applied {len(ops)} normalized structured edits in staging workspace "
                    f"(schema={structured_diag.get('schema_detected')})."
                )
            except Exception as structured_error:
                error_diag = getattr(structured_error, "diagnostics", None)
                if isinstance(error_diag, dict):
                    structured_diag.update(error_diag)
                generation_notes.append(f"Structured edit attempt failed: {structured_error}")
                structured_diag["fallback_used"] = True
                raw_debug_path = self._write_llm_raw_response_debug_file(
                    workspace_root=workspace_root,
                    patch_id=patch_id,
                    diagnostics=structured_diag,
                )
                if raw_debug_path:
                    generation_notes.append(f"Stored redacted LLM raw response at {raw_debug_path}.")
                try:
                    fallback_result = self._apply_deterministic_fallback_to_staging(
                        task=task,
                        patch_id=patch_id,
                        staging_root=staging.staging_root,
                        derived_targets=derived_targets,
                    )
                    structured_diag["normalized_ops_count"] = int(fallback_result.get("normalized_ops_count", 0))
                    structured_diag["fallback_file_targets"] = list(fallback_result.get("file_targets", []))
                    generation_mode = str(fallback_result.get("mode") or "deterministic-fallback")
                    for note in fallback_result.get("notes", []):
                        generation_notes.append(str(note))
                except Exception as diff_error:
                    generation_notes.append(f"Deterministic fallback failed: {diff_error}")
                    try:
                        candidate_diff = self._generate_patch_text(
                            task=task,
                            patch_id=patch_id,
                            plan_text=plan_text,
                            target_paths=derived_targets,
                        )
                        self._apply_candidate_diff_to_staging(
                            staging_root=staging.staging_root,
                            patch_id=patch_id,
                            patch_text=candidate_diff,
                        )
                        generation_mode = "llm-diff-applied-in-staging"
                        generation_notes.append("Applied LLM unified diff candidate in staging workspace.")
                    except Exception as llm_diff_error:
                        self._set_patch_status(patch_id, "failed")
                        self.audit.log(
                            chat_id=chat_id,
                            user_id=user_id,
                            action_type="patch_generate",
                            patch_id=patch_id,
                            result="error",
                            details=(
                                "structured+deterministic+diff generation failed: "
                                f"{structured_error} | {diff_error} | {llm_diff_error}"
                            ),
                        )
                        return (
                            "Dev Agent patch generation failed.\n"
                            f"patch_id: {patch_id}\n"
                            f"Structured edit error: {structured_error}\n"
                            f"Deterministic fallback error: {diff_error}\n"
                            f"Unified diff fallback error: {llm_diff_error}\n"
                            + self._format_patch_failure_diagnostics(structured_diag)
                            + "\n"
                            "No patch file was created."
                        )

        patch_text = generate_unified_diff_between_trees(
            source_root=self.repo_root,
            staging_root=staging.staging_root,
            include_roots=DEFAULT_STAGING_ROOTS,
        )
        if not patch_text.strip():
            self._set_patch_status(patch_id, "failed")
            self.audit.log(
                chat_id=chat_id,
                user_id=user_id,
                action_type="patch_generate",
                patch_id=patch_id,
                result="error",
                details="No file changes detected in staging workspace.",
            )
            return (
                "Dev Agent patch generation produced no file changes.\n"
                f"patch_id: {patch_id}\n"
                "This is treated as failure for a patch task.\n"
                "Try a more specific task (exact files/interfaces), or run `/dev plan ...` first."
            )

        try:
            patch_path = self.toolbox.write_patch_file(patch_id, patch_text)
            inspection = self.toolbox.inspect_patch_file(patch_id)
        except (PatchError, PermissionError, ValueError) as error:
            self._set_patch_status(patch_id, "failed")
            self.audit.log(
                chat_id=chat_id,
                user_id=user_id,
                action_type="patch_generate",
                patch_id=patch_id,
                result="error",
                details=f"final patch validation/write failed: {error}",
            )
            return f"Dev Agent patch generation failed while writing final diff: {error}"

        if not inspection.affected_files:
            self._set_patch_status(patch_id, "failed")
            self.audit.log(
                chat_id=chat_id,
                user_id=user_id,
                action_type="patch_generate",
                patch_id=patch_id,
                result="error",
                details="Patch diff generated but changed_files list is empty.",
            )
            return (
                "Dev Agent patch generation failed: final patch contains no changed files.\n"
                f"patch_id: {patch_id}"
            )

        test_summary = self.toolbox.run_core_tests(include_pytest_if_present=True)
        record = {
            "patch_id": patch_id,
            "task": task,
            "status": "proposed",
            "created_at": self._utc_iso(),
            "patch_path": os.path.relpath(patch_path, self.repo_root).replace("\\", "/"),
            "affected_files": inspection.affected_files,
            "touches_outside_core": inspection.touches_outside_core,
            "tests_success": test_summary.success,
            "test_results": test_summary.command_results,
            "plan_text": plan_text,
            "generation_mode": generation_mode,
            "generation_notes": generation_notes[-8:],
            "workspace_root": os.path.relpath(workspace_root, self.repo_root).replace("\\", "/"),
            "structured_edit_diagnostics": structured_diag,
        }
        self._upsert_patch_record(record)
        self.audit.log(
            chat_id=chat_id,
            user_id=user_id,
            action_type="patch_generate",
            affected_files=inspection.affected_files,
            patch_id=patch_id,
            result="ok",
            details=task,
        )
        self._obs_log(
            event_type="dev_patch_completed",
            status="ok",
            patch_id=patch_id,
            chat_id=chat_id,
            user_id=user_id,
            duration_ms=None,
            metadata={
                "generation_mode": generation_mode,
                "changed_files": inspection.affected_files,
                "tests_success": bool(test_summary.success),
            },
        )

        file_list_text = "\n".join(f"- {path}" for path in inspection.affected_files[:12])
        if len(inspection.affected_files) > 12:
            file_list_text += f"\n- ... (+{len(inspection.affected_files) - 12} more)"

        approval_hint = (
            f"/dev apply {patch_id}"
            if not inspection.touches_outside_core
            else f"/dev apply {patch_id} (will require final `APPLY {patch_id}` confirmation because it touches files outside core/)"
        )

        return (
            "GenesisDevAgent Patch Proposal\n"
            f"patch_id: {patch_id}\n"
            f"task: {task}\n"
            f"patch_file: core/.patches/{patch_id}.diff\n"
            f"generation_mode: {generation_mode}\n"
            f"changed_files:\n{file_list_text if file_list_text else '- (none detected)'}\n\n"
            "test_results:\n"
            f"{test_summary.format_text()}\n\n"
            "generation_notes:\n"
            + ("\n".join(f"- {note}" for note in generation_notes[-5:]) if generation_notes else "- none")
            + "\n\n"
            + "structured_edit_diagnostics:\n"
            + self._format_patch_success_diagnostics(structured_diag)
            + "\n\n"
            + "workflow:\n"
            "A) Plan -> completed\n"
            "B) Patch -> completed\n"
            "C) Test -> completed\n"
            "D) Report -> completed\n"
            "E) Await Apply -> pending\n\n"
            f"Next steps: `{approval_hint}` or `/dev abort {patch_id}`"
        )

    def cmd_diff(self, *, patch_id: str, chat_id: Optional[int], user_id: Optional[int]) -> str:
        patch_id = patch_id.strip()
        if not patch_id:
            return "Usage: /dev diff <patch_id>"

        summary = self.toolbox.summarize_patch_file(patch_id)
        self.audit.log(
            chat_id=chat_id,
            user_id=user_id,
            action_type="diff_preview",
            patch_id=patch_id,
            affected_files=summary.get("affected_files") or [],
            result="ok" if summary.get("is_valid") else "warning",
        )

        files = summary.get("affected_files") or []
        file_lines = [f"- {path}" for path in files[:20]]
        if len(files) > 20:
            file_lines.append(f"- ... (+{len(files)-20} more)")
        if not file_lines:
            file_lines = ["- (none)"]

        hunk_headers = summary.get("hunk_headers") or []
        hunk_lines = [f"- {header}" for header in hunk_headers[:12]]
        if len(hunk_headers) > 12:
            hunk_lines.append(f"- ... (+{len(hunk_headers)-12} more hunks)")
        if not hunk_lines:
            hunk_lines = ["- (no hunks found)"]

        validity = "VALID" if summary.get("is_valid") else "INVALID"
        warnings: List[str] = []
        if summary.get("touches_outside_core"):
            warnings.append("touches files outside core/ (extra APPLY confirmation required)")
        if summary.get("has_binary_diff"):
            warnings.append("contains binary diff (blocked)")
        for err in summary.get("validation_errors") or []:
            warnings.append(err)

        warning_block = "\n".join(f"- {w}" for w in warnings) if warnings else "- none"

        return (
            "Dev Agent Patch Preview (safe summary)\n"
            f"patch_id: {patch_id}\n"
            f"patch_file: {summary.get('patch_path')}\n"
            f"validation: {validity}\n"
            f"stats: +{summary.get('additions')} / -{summary.get('removals')} lines, "
            f"hunks={len(hunk_headers)}, files={len(files)}, total_lines={summary.get('line_count')}\n\n"
            "changed_files:\n"
            + "\n".join(file_lines)
            + "\n\nhunks:\n"
            + "\n".join(hunk_lines)
            + "\n\nwarnings:\n"
            + warning_block
            + "\n\nNext: `/dev apply "
            + patch_id
            + "` or `/dev abort "
            + patch_id
            + "`"
        )

    def cmd_test(self, *, chat_id: Optional[int], user_id: Optional[int]) -> str:
        test_summary = self.toolbox.run_core_tests(include_pytest_if_present=True)
        self._obs_log(
            event_type="dev_test_completed",
            status="ok" if test_summary.success else "failed",
            chat_id=chat_id,
            user_id=user_id,
            metadata={"tests_success": bool(test_summary.success), "commands": test_summary.command_results},
        )
        self.audit.log(
            chat_id=chat_id,
            user_id=user_id,
            action_type="test_run",
            result="ok" if test_summary.success else "failed",
        )
        return (
            "Dev Agent Test Run\n"
            f"result: {'PASS' if test_summary.success else 'FAIL'}\n"
            "commands:\n"
            f"{test_summary.format_text()}\n\n"
            "Note: only whitelisted commands are executed (core unittest discover, optional pytest core/tests)."
        )

    def cmd_apply(self, *, patch_id: str, chat_id: Optional[int], user_id: Optional[int]) -> str:
        patch_id = patch_id.strip()
        if not patch_id:
            return "Usage: /dev apply <patch_id>"

        inspection = self.toolbox.inspect_patch_file(patch_id)
        if inspection.touches_outside_core:
            if chat_id is None:
                return "This patch touches files outside core/ and requires chat-bound APPLY confirmation."
            self.state.setdefault("pending_apply_confirmations", {})[str(chat_id)] = {
                "patch_id": patch_id,
                "requested_at": self._utc_iso(),
                "user_id": user_id,
            }
            self._set_patch_status(patch_id, "pending_apply_confirmation")
            self.audit.log(
                chat_id=chat_id,
                user_id=user_id,
                action_type="apply_request",
                affected_files=inspection.affected_files,
                patch_id=patch_id,
                result="pending_confirmation",
                details="Patch touches files outside core/",
            )
            return (
                "Dev Agent APPLY confirmation required.\n"
                f"patch_id: {patch_id}\n"
                "This patch touches files outside core/.\n"
                f"Reply exactly with `APPLY {patch_id}` to confirm, or `ABORT {patch_id}` to cancel."
            )

        return self._apply_patch_now(chat_id=chat_id, user_id=user_id, patch_id=patch_id)

    def cmd_abort(self, *, patch_id: str, chat_id: Optional[int], user_id: Optional[int]) -> str:
        patch_id = patch_id.strip()
        if not patch_id:
            return "Usage: /dev abort <patch_id>"

        self._clear_pending_for_patch(chat_id=chat_id, patch_id=patch_id)
        self._set_patch_status(patch_id, "aborted")
        self.audit.log(
            chat_id=chat_id,
            user_id=user_id,
            action_type="abort",
            patch_id=patch_id,
            result="aborted",
        )
        return f"Dev Agent patch aborted: {patch_id}"

    def _apply_with_confirmation(self, *, chat_id: Optional[int], user_id: Optional[int], patch_id: str) -> str:
        self._clear_pending_for_patch(chat_id=chat_id, patch_id=patch_id)
        return self._apply_patch_now(chat_id=chat_id, user_id=user_id, patch_id=patch_id, confirmed=True)

    def _abort_pending_confirmation(self, *, chat_id: Optional[int], user_id: Optional[int], patch_id: str) -> str:
        self._clear_pending_for_patch(chat_id=chat_id, patch_id=patch_id)
        self._set_patch_status(patch_id, "aborted")
        self.audit.log(
            chat_id=chat_id,
            user_id=user_id,
            action_type="apply_confirm_abort",
            patch_id=patch_id,
            result="aborted",
        )
        return f"Dev Agent apply confirmation cancelled for patch {patch_id}."

    def _apply_patch_now(
        self,
        *,
        chat_id: Optional[int],
        user_id: Optional[int],
        patch_id: str,
        confirmed: bool = False,
    ) -> str:
        inspection = self.toolbox.inspect_patch_file(patch_id)
        try:
            result = self.toolbox.apply_patch_file(patch_id)
            self._set_patch_status(patch_id, "applied")
            test_summary = self.toolbox.run_core_tests(include_pytest_if_present=True)
            self._attach_test_results(patch_id, test_summary.command_results, test_summary.success)
            self.audit.log(
                chat_id=chat_id,
                user_id=user_id,
                action_type="apply",
                affected_files=result.affected_files,
                patch_id=patch_id,
                result="ok",
                details=("confirmed" if confirmed else "direct_apply"),
            )
            return (
                "Dev Agent patch applied.\n"
                f"patch_id: {patch_id}\n"
                f"method: {result.method}\n"
                "changed_files:\n"
                + "\n".join(f"- {path}" for path in result.affected_files[:20])
                + ("\n" if result.affected_files else "- (none)\n")
                + "\n"
                + "test_results:\n"
                + test_summary.format_text()
            )
        except Exception as error:
            self._set_patch_status(patch_id, "apply_failed")
            self.audit.log(
                chat_id=chat_id,
                user_id=user_id,
                action_type="apply",
                affected_files=inspection.affected_files,
                patch_id=patch_id,
                result="error",
                details=str(error),
            )
            return f"Dev Agent apply failed for {patch_id}: {error}"

    def _generate_structured_edit_ops_with_retry(
        self,
        *,
        task: str,
        patch_id: str,
        plan_text: str,
        target_paths: List[str],
    ) -> Tuple[List[FileOp], Dict[str, Any]]:
        diagnostics: Dict[str, Any] = {
            "json_extraction_succeeded": False,
            "schema_detected": "unknown",
            "normalized_ops_count": 0,
            "derived_targets": list(target_paths),
            "fallback_used": False,
            "fallback_file_targets": [],
            "retry_used": False,
            "errors": [],
            "_raw_attempts": [],
        }

        try:
            raw = self._request_structured_edit_plan_text(
                task=task,
                patch_id=patch_id,
                plan_text=plan_text,
                target_paths=target_paths,
                retry_mode=False,
            )
            diagnostics["_raw_attempts"].append({"attempt": "first", "text": raw})
            ops, step_diag = self._normalize_edit_plan_with_diagnostics(raw)
            diagnostics.update(step_diag)
            diagnostics["derived_targets"] = list(target_paths)
            return ops, diagnostics
        except Exception as error:
            diagnostics.update(self._best_effort_normalization_diagnostics(raw if 'raw' in locals() else None))
            diagnostics["derived_targets"] = list(target_paths)
            diagnostics["errors"].append(f"first_attempt: {error}")

        diagnostics["retry_used"] = True
        raw_retry = self._request_structured_edit_plan_text(
            task=task,
            patch_id=patch_id,
            plan_text=plan_text,
            target_paths=target_paths,
            retry_mode=True,
        )
        diagnostics["_raw_attempts"].append({"attempt": "retry", "text": raw_retry})
        try:
            ops, step_diag = self._normalize_edit_plan_with_diagnostics(raw_retry)
            diagnostics.update(step_diag)
            diagnostics["derived_targets"] = list(target_paths)
            diagnostics["retry_used"] = True
            return ops, diagnostics
        except Exception as error:
            diagnostics.update(self._best_effort_normalization_diagnostics(raw_retry))
            diagnostics["derived_targets"] = list(target_paths)
            diagnostics["errors"].append(f"retry_attempt: {error}")
            failure = ValueError(
                "Structured edit normalization failed after retry. "
                + self._format_patch_failure_diagnostics(diagnostics)
            )
            setattr(failure, "diagnostics", diagnostics)
            raise failure from error

    def _request_structured_edit_plan_text(
        self,
        *,
        task: str,
        patch_id: str,
        plan_text: str,
        target_paths: List[str],
        retry_mode: bool,
    ) -> str:
        role_prompt = self._load_dev_role_prompt()
        if self.llm_generate is None:
            raise RuntimeError("LLM backend unavailable for structured edit generation.")

        context_tree = "\n".join(self.toolbox.list_core_tree(max_entries=220))
        target_block = "\n".join(f"- {path}" for path in target_paths) if target_paths else "- (none)"
        retry_hint = (
            "RETRY MODE: previous output schema was invalid. Use ONLY one of the accepted schemas below and "
            "ensure at least one operation targets the listed target paths.\n\n"
            if retry_mode
            else ""
        )
        prompt = (
            "Generate a JSON edit plan for a staging workspace.\n"
            + retry_hint
            + "Output may include prose, but MUST contain one top-level JSON object.\n"
            "Accepted schemas (any one is fine):\n"
            "1) {\"edits\":[{\"path\":\"...\",\"op\":\"write|delete|create|upsert|remove|unlink\",\"content\":\"...\"}]}\n"
            "2) {\"operations\":[{\"type\":\"write_file|delete_file|put|remove\",\"path\":\"...\",\"content\":\"...\"}]}\n"
            "3) {\"writes\":[{\"path\":\"...\",\"content\":\"...\"}],\"deletes\":[\"...\" or {\"path\":\"...\"}]}\n"
            "4) {\"files\":{\"path/to/file\":\"full content\", ...}}\n\n"
            "Rules:\n"
            "- Prefer core/ changes\n"
            "- Full file content for writes (not partial patches)\n"
            "- No binary files\n"
            "- No secrets/tokens\n"
            "- Only use paths under core/, src/, or roles/\n"
            "- Use at least one of the target paths listed below\n\n"
            f"Target paths:\n{target_block}\n\n"
            f"Task: {task}\n"
            f"patch_id: {patch_id}\n\n"
            f"Plan:\n{plan_text}\n\n"
            "Core tree snapshot:\n"
            f"{context_tree}\n"
        )
        return self._dev_llm_generate(
            stage="structured_edit_plan_retry" if retry_mode else "structured_edit_plan",
            role_prompt=role_prompt,
            prompt=prompt,
            patch_id=patch_id,
            task=task,
        )

    def normalize_edit_plan(self, raw_text: str) -> List[FileOp]:
        ops, _ = self._normalize_edit_plan_with_diagnostics(raw_text)
        return ops

    def _best_effort_normalization_diagnostics(self, raw_text: Optional[str]) -> Dict[str, Any]:
        diagnostics: Dict[str, Any] = {}
        try:
            payload = self._extract_first_json_object(raw_text)
            diagnostics["json_extraction_succeeded"] = True
            if isinstance(payload, dict):
                diagnostics["schema_detected"] = self._detect_edit_plan_schema(payload)
        except Exception:
            diagnostics["json_extraction_succeeded"] = False
        return diagnostics

    def _normalize_edit_plan_with_diagnostics(self, raw_text: str) -> Tuple[List[FileOp], Dict[str, Any]]:
        diagnostics: Dict[str, Any] = {
            "json_extraction_succeeded": False,
            "schema_detected": "unknown",
            "normalized_ops_count": 0,
            "errors": [],
        }
        payload = self._extract_first_json_object(raw_text)
        diagnostics["json_extraction_succeeded"] = True
        if not isinstance(payload, dict):
            raise ValueError("Top-level JSON payload is not an object.")

        ops: List[FileOp] = []
        schema = self._detect_edit_plan_schema(payload)
        diagnostics["schema_detected"] = schema

        if schema == "edits":
            edits = payload.get("edits")
            if not isinstance(edits, list):
                raise ValueError("Schema `edits` requires a list.")
            for item in edits:
                if not isinstance(item, dict):
                    raise ValueError("Each `edits` entry must be an object.")
                op_name = item.get("op") or item.get("type") or item.get("action")
                path = item.get("path")
                content = item.get("content")
                ops.append(self._build_file_op(op_name=op_name, path=path, content=content))
        elif schema == "operations":
            operations = payload.get("operations")
            if not isinstance(operations, list):
                raise ValueError("Schema `operations` requires a list.")
            for item in operations:
                if not isinstance(item, dict):
                    raise ValueError("Each `operations` entry must be an object.")
                op_name = item.get("type") or item.get("op") or item.get("action")
                path = item.get("path") or item.get("file")
                content = item.get("content") or item.get("text")
                ops.append(self._build_file_op(op_name=op_name, path=path, content=content))
        elif schema == "writes_deletes":
            writes = payload.get("writes") or []
            deletes = payload.get("deletes") or []
            if not isinstance(writes, list) or not isinstance(deletes, list):
                raise ValueError("Schema `writes/deletes` requires lists.")
            for item in writes:
                if not isinstance(item, dict):
                    raise ValueError("Each `writes` entry must be an object.")
                ops.append(
                    self._build_file_op(
                        op_name="write",
                        path=item.get("path"),
                        content=item.get("content"),
                    )
                )
            for item in deletes:
                if isinstance(item, dict):
                    path = item.get("path")
                else:
                    path = item
                ops.append(self._build_file_op(op_name="delete", path=path, content=None))
        elif schema == "files_map":
            files_map = payload.get("files")
            if not isinstance(files_map, dict):
                raise ValueError("Schema `files` requires an object map.")
            for path, content in files_map.items():
                ops.append(self._build_file_op(op_name="write", path=path, content=content))
        else:
            raise ValueError("Unrecognized structured edit plan schema.")

        if not ops:
            raise ValueError("Structured edit plan contains no normalized operations.")

        diagnostics["normalized_ops_count"] = len(ops)
        return ops, diagnostics

    def _detect_edit_plan_schema(self, payload: Dict[str, Any]) -> str:
        if "edits" in payload:
            return "edits"
        if "operations" in payload:
            return "operations"
        if "writes" in payload or "deletes" in payload:
            return "writes_deletes"
        if "files" in payload and isinstance(payload.get("files"), dict):
            return "files_map"
        return "unknown"

    def _build_file_op(self, *, op_name: Any, path: Any, content: Any) -> FileOp:
        normalized_type = self._normalize_op_type(op_name)
        normalized_path = self._validate_and_normalize_edit_path(path)
        if normalized_type == "write":
            if not isinstance(content, str):
                raise ValueError(f"Write operation requires string content for path `{normalized_path}`.")
            return FileOp(type="write", path=normalized_path, content=content)
        return FileOp(type="delete", path=normalized_path, content=None)

    def _normalize_op_type(self, op_name: Any) -> str:
        if not isinstance(op_name, str):
            # Default to write when schema implies file map, else error at caller with explicit value.
            raise ValueError("Operation type/op is missing or not a string.")
        key = op_name.strip().lower()
        write_aliases = {"write", "create", "upsert", "write_file", "put"}
        delete_aliases = {"delete", "remove", "unlink", "delete_file"}
        if key in write_aliases:
            return "write"
        if key in delete_aliases:
            return "delete"
        raise ValueError(f"Unsupported operation alias: {op_name}")

    def _validate_and_normalize_edit_path(self, path: Any) -> str:
        if not isinstance(path, str) or not path.strip():
            raise ValueError("Operation path must be a non-empty string.")
        normalized = path.strip().replace("\\", "/")
        if normalized.startswith("/"):
            raise ValueError(f"Absolute paths are not allowed: {normalized}")
        if re.match(r"^[A-Za-z]:/", normalized):
            raise ValueError(f"Absolute paths are not allowed: {normalized}")
        normalized = os.path.normpath(normalized).replace("\\", "/")
        if normalized in {".", ""} or normalized.startswith("../") or normalized == "..":
            raise ValueError(f"Parent-path traversal is not allowed: {path}")
        return normalized

    def _ops_to_edit_plan_payload(self, ops: List[FileOp]) -> Dict[str, object]:
        writes: List[Dict[str, str]] = []
        deletes: List[str] = []
        for op in ops:
            if op.type == "write":
                writes.append({"path": op.path, "content": op.content or ""})
            elif op.type == "delete":
                deletes.append(op.path)
        return {"writes": writes, "deletes": deletes}

    def _apply_candidate_diff_to_staging(
        self,
        *,
        staging_root: str,
        patch_id: str,
        patch_text: str,
    ):
        if not patch_text.strip():
            raise PatchError("Unified diff fallback produced empty output.")
        staging_patch_manager = PatchManager(repo_root=staging_root)
        inspection = staging_patch_manager.inspect_patch_text(patch_text)
        if not inspection.affected_files:
            raise PatchError("Unified diff fallback contains no file targets.")
        for rel_path in inspection.affected_files:
            if not any(
                rel_path == root or rel_path.startswith(root + "/")
                for root in DEFAULT_STAGING_ROOTS
            ):
                raise PatchError(
                    f"Unified diff fallback contains path outside staging roots ({', '.join(DEFAULT_STAGING_ROOTS)}): {rel_path}"
                )
        temp_patch_id = f"stage-{patch_id}"
        staging_patch_manager.write_patch(temp_patch_id, patch_text)
        staging_patch_manager.apply_patch(temp_patch_id)

    def _extract_first_json_object(self, raw: Optional[str]) -> object:
        text = (raw or "").strip()
        if not text:
            raise ValueError("Empty response.")
        if text.startswith("```"):
            lines = text.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            text = "\n".join(lines).strip()

        # Direct parse first.
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

        start_index = None
        depth = 0
        in_string = False
        escaped = False
        for idx, ch in enumerate(text):
            if in_string:
                if escaped:
                    escaped = False
                    continue
                if ch == "\\":
                    escaped = True
                    continue
                if ch == '"':
                    in_string = False
                continue
            if ch == '"':
                in_string = True
                continue
            if ch == "{":
                if depth == 0:
                    start_index = idx
                depth += 1
                continue
            if ch == "}":
                if depth == 0:
                    continue
                depth -= 1
                if depth == 0 and start_index is not None:
                    candidate = text[start_index : idx + 1]
                    try:
                        parsed = json.loads(candidate)
                    except json.JSONDecodeError:
                        start_index = None
                        continue
                    if isinstance(parsed, dict):
                        return parsed
                    start_index = None
        raise ValueError("No valid top-level JSON object found in response.")

    def derive_target_paths_from_task(self, task: str) -> List[str]:
        text = (task or "").strip()
        if not text:
            return []

        explicit_matches = re.findall(
            r"\b(?:core|src|roles)/[A-Za-z0-9._/\-]+(?:\.[A-Za-z0-9]+)?\b",
            text,
        )
        normalized: List[str] = []
        seen = set()
        for match in explicit_matches:
            try:
                rel_path = self._validate_and_normalize_edit_path(match)
            except ValueError:
                continue
            if self._is_disallowed_dev_target(rel_path):
                continue
            if rel_path not in seen:
                seen.add(rel_path)
                normalized.append(rel_path)
        if normalized:
            return normalized

        lowered = text.lower()
        keyword_map = [
            ("event ledger", "core/event_ledger/"),
            ("event_ledger", "core/event_ledger/"),
            ("policy", "core/policy_engine/"),
            ("approval", "core/approval_manager/"),
            ("registry", "core/action_registry/"),
            ("scheduler", "core/scheduler/"),
            ("watcher", "core/watchers/"),
            ("watchers", "core/watchers/"),
            ("memory", "core/memory/"),
            ("dev agent", "core/dev_agent/"),
        ]
        for keyword, path in keyword_map:
            if keyword in lowered and path not in seen:
                if self._is_disallowed_dev_target(path):
                    continue
                seen.add(path)
                normalized.append(path)
        return normalized

    def _is_disallowed_dev_target(self, rel_path: str) -> bool:
        normalized = (rel_path or "").strip().replace("\\", "/")
        if not normalized:
            return True
        if normalized.endswith(".db"):
            return True
        runtime_prefixes = ("core/.state", "core/.audit", "core/.patches")
        for prefix in runtime_prefixes:
            if normalized == prefix or normalized.startswith(prefix + "/"):
                return True
        return False

    def _is_directory_target(self, rel_path: str) -> bool:
        normalized = (rel_path or "").replace("\\", "/").rstrip("/")
        if not normalized:
            return False
        base = os.path.basename(normalized)
        return "." not in base

    def _normalize_derived_targets(self, targets: List[str]) -> List[str]:
        normalized: List[str] = []
        seen = set()
        for target in targets:
            try:
                rel_path = self._validate_and_normalize_edit_path(target)
            except ValueError:
                continue
            if self._is_disallowed_dev_target(rel_path):
                continue
            if target.endswith("/") and not rel_path.endswith("/"):
                rel_path = rel_path + "/"
            if rel_path in seen:
                continue
            seen.add(rel_path)
            normalized.append(rel_path)
        return normalized

    def _apply_deterministic_fallback_to_staging(
        self,
        *,
        task: str,
        patch_id: str,
        staging_root: str,
        derived_targets: List[str],
    ) -> Dict[str, Any]:
        normalized_targets = self._normalize_derived_targets(derived_targets)
        ops, ensured_dirs, notes, mode = self._build_fallback_ops_from_targets(
            task=task,
            derived_targets=normalized_targets,
        )

        for rel_dir in ensured_dirs:
            self._ensure_staging_directory(staging_root=staging_root, rel_dir=rel_dir)

        if not ops:
            raise ValueError(
                "Deterministic fallback produced no file operations. "
                "Include at least one explicit file path (for example `core/dev_agent/README.md`)."
            )

        self._validate_python_write_ops(ops)

        apply_structured_edits_to_staging(
            staging_root=staging_root,
            edit_plan=self._ops_to_edit_plan_payload(ops),
            allowed_roots=DEFAULT_STAGING_ROOTS,
        )

        file_targets = [op.path for op in ops if op.type == "write"]
        note_lines = list(notes)
        note_lines.append(f"Deterministic fallback wrote {len(file_targets)} file(s) from derived targets.")
        if ensured_dirs:
            note_lines.append(f"Ensured {len(ensured_dirs)} directory target(s) in staging.")
        return {
            "mode": mode,
            "normalized_ops_count": len(ops),
            "file_targets": file_targets,
            "notes": note_lines,
            "patch_id": patch_id,
        }

    def _build_fallback_ops_from_targets(
        self,
        *,
        task: str,
        derived_targets: List[str],
    ) -> Tuple[List[FileOp], List[str], List[str], str]:
        normalized_targets = self._normalize_derived_targets(derived_targets)
        strict_deterministic = self._is_strict_deterministic_task(task)
        if self._should_use_approval_manager_templates(task=task, derived_targets=normalized_targets):
            files_map = self._approval_manager_template_files()
            ops = [self._build_file_op(op_name="write", path=path, content=content) for path, content in files_map.items()]
            return (
                ops,
                ["core/approval_manager/", "core/tests/"],
                ["Used deterministic Approval Manager v1 template pack (no LLM JSON required)."],
                "deterministic-approval-manager-template",
            )
        if self._should_use_action_registry_templates(task=task, derived_targets=normalized_targets):
            files_map = self._action_registry_template_files()
            ops = [self._build_file_op(op_name="write", path=path, content=content) for path, content in files_map.items()]
            return (
                ops,
                ["core/action_registry/", "core/tests/"],
                ["Used deterministic Action Registry template pack (no LLM JSON required)."],
                "deterministic-action-registry-template",
            )
        if self._should_use_event_ledger_templates(task=task, derived_targets=normalized_targets):
            files_map = self._event_ledger_template_files()
            ops = [self._build_file_op(op_name="write", path=path, content=content) for path, content in files_map.items()]
            return (
                ops,
                ["core/event_ledger/", "core/tests/"],
                ["Used deterministic Event Ledger v1 template pack (no LLM JSON required)."],
                "deterministic-event-ledger-template",
            )
        if strict_deterministic:
            raise ValueError(
                "Task requested DETERMINISTIC generation but no deterministic template pack matches it. "
                "Supported deterministic packs: event_ledger, action_registry, approval_manager."
            )

        ops: List[FileOp] = []
        ensured_dirs: List[str] = []
        notes: List[str] = []
        for target in normalized_targets:
            if self._is_directory_target(target):
                rel_dir = target if target.endswith("/") else target + "/"
                if not self._is_disallowed_dev_target(rel_dir.rstrip("/")):
                    ensured_dirs.append(rel_dir)
                continue
            content = self._deterministic_fallback_file_content(task=task, rel_path=target)
            ops.append(self._build_file_op(op_name="write", path=target, content=content))

        if ops:
            notes.append("Built deterministic fallback write ops directly from derived target file paths.")
        return ops, ensured_dirs, notes, "deterministic-target-fallback"

    def _should_use_action_registry_templates(self, *, task: str, derived_targets: List[str]) -> bool:
        lowered = (task or "").lower()
        if "action registry" in lowered or "phase 2.2" in lowered:
            return True
        if "core/action_registry" in lowered:
            return True
        for path in derived_targets:
            normalized = path.rstrip("/")
            if normalized == "core/action_registry" or normalized.startswith("core/action_registry/"):
                return True
        return False

    def _deterministic_template_mode_for_task(self, *, task: str, derived_targets: List[str]) -> Optional[str]:
        if self._should_use_action_registry_templates(task=task, derived_targets=derived_targets):
            return "action-registry"
        if self._should_use_approval_manager_templates(task=task, derived_targets=derived_targets):
            return "approval-manager"
        if self._should_use_event_ledger_templates(task=task, derived_targets=derived_targets):
            return "event-ledger"
        return None

    def _is_strict_deterministic_task(self, task: str) -> bool:
        return bool(re.search(r"\bdeterministic\b", (task or ""), flags=re.IGNORECASE))

    def _should_use_approval_manager_templates(self, *, task: str, derived_targets: List[str]) -> bool:
        lowered = (task or "").lower()
        if "approval manager" in lowered or "phase 2.4" in lowered:
            return True
        if "core/approval_manager" in lowered:
            return True
        for path in derived_targets:
            normalized = path.rstrip("/")
            if normalized == "core/approval_manager" or normalized.startswith("core/approval_manager/"):
                return True
        return False

    def _should_use_event_ledger_templates(self, *, task: str, derived_targets: List[str]) -> bool:
        lowered = (task or "").lower()
        if "event ledger" in lowered or "event_ledger" in lowered:
            return True
        for path in derived_targets:
            normalized = path.rstrip("/")
            if normalized == "core/event_ledger" or normalized.startswith("core/event_ledger/"):
                return True
        return False

    def _event_ledger_template_files(self) -> Dict[str, str]:
        return {
            "core/event_ledger/__init__.py": self._dedent_block(
                """
                from .event import LedgerEvent
                from .ledger import EventLedger
                from .sqlite_ledger import SqliteEventLedger, default_event_ledger_db_path

                __all__ = ["LedgerEvent", "EventLedger", "SqliteEventLedger", "default_event_ledger_db_path"]
                """
            ),
            "core/event_ledger/event.py": self._dedent_block(
                """
                from __future__ import annotations

                from dataclasses import dataclass
                from typing import Any, Dict, Optional


                @dataclass(frozen=True)
                class LedgerEvent:
                    seq: int
                    event_id: str
                    timestamp: str
                    event_type: str
                    payload: Dict[str, Any]
                    payload_canonical_json: str
                    payload_hash: str
                    prev_hash: str
                    event_hash: str
                    metadata_json: Optional[str] = None
                """
            ),
            "core/event_ledger/ledger.py": self._dedent_block(
                """
                from __future__ import annotations

                from abc import ABC, abstractmethod
                from typing import Any, Dict, List, Optional

                from .event import LedgerEvent


                class EventLedger(ABC):
                    @abstractmethod
                    def append(
                        self,
                        *,
                        event_type: str,
                        payload: Dict[str, Any],
                        timestamp: Optional[str] = None,
                        event_id: Optional[str] = None,
                    ) -> LedgerEvent:
                        raise NotImplementedError

                    @abstractmethod
                    def get(self, event_id: str) -> Optional[LedgerEvent]:
                        raise NotImplementedError

                    @abstractmethod
                    def query(self, *, event_type: Optional[str] = None, limit: int = 100) -> List[LedgerEvent]:
                        raise NotImplementedError
                """
            ),
            "core/event_ledger/sqlite_ledger.py": self._event_ledger_sqlite_template(),
            "core/tests/test_event_ledger.py": self._event_ledger_tests_template(),
        }

    def _action_registry_template_files(self) -> Dict[str, str]:
        return {
            "core/action_registry/__init__.py": self._dedent_block(
                """
                from .action_types import ActionRisk
                from .registry import ActionRegistry, ActionSpec, UnknownActionError, ValidationError
                from .schemas import (
                    CreateCalendarEventInput,
                    DraftMessageInput,
                    DraftPlanInput,
                    LedgerQueryInput,
                    PostSocialInput,
                    SendFileInput,
                    SendMessageInput,
                    SummarizeEventsInput,
                )

                __all__ = [
                    "ActionRegistry",
                    "ActionRisk",
                    "ActionSpec",
                    "UnknownActionError",
                    "ValidationError",
                    "DraftMessageInput",
                    "DraftPlanInput",
                    "SummarizeEventsInput",
                    "LedgerQueryInput",
                    "SendMessageInput",
                    "CreateCalendarEventInput",
                    "SendFileInput",
                    "PostSocialInput",
                ]
                """
            ),
            "core/action_registry/action_types.py": self._dedent_block(
                """
                from __future__ import annotations

                from enum import Enum


                class ActionRisk(str, Enum):
                    GREEN = "GREEN"
                    YELLOW = "YELLOW"
                    RED = "RED"
                """
            ),
            "core/action_registry/schemas.py": self._dedent_block(
                """
                from __future__ import annotations

                from dataclasses import dataclass
                from typing import List, Optional


                @dataclass(frozen=True)
                class DraftMessageInput:
                    content: str
                    channel: Optional[str] = None


                @dataclass(frozen=True)
                class DraftPlanInput:
                    title: str
                    steps: List[str]


                @dataclass(frozen=True)
                class SummarizeEventsInput:
                    user_id: str
                    since_ts: Optional[str] = None
                    limit: int = 200


                @dataclass(frozen=True)
                class LedgerQueryInput:
                    user_id: str
                    since_ts: Optional[str] = None
                    limit: int = 200
                    event_type: Optional[str] = None


                @dataclass(frozen=True)
                class SendMessageInput:
                    channel: str
                    content: str


                @dataclass(frozen=True)
                class CreateCalendarEventInput:
                    title: str
                    start_iso: str
                    end_iso: str
                    location: Optional[str] = None
                    description: Optional[str] = None


                @dataclass(frozen=True)
                class SendFileInput:
                    path: str


                @dataclass(frozen=True)
                class PostSocialInput:
                    platform: str
                    content: str
                """
            ),
            "core/action_registry/registry.py": self._action_registry_registry_template(),
            "core/tests/test_action_registry.py": self._action_registry_tests_template(),
        }

    def _approval_manager_template_files(self) -> Dict[str, str]:
        return {
            "core/approval_manager/__init__.py": self._dedent_block(
                """
                from .manager import ApprovalManager, ApprovalRequest

                __all__ = ["ApprovalManager", "ApprovalRequest"]
                """
            ),
            "core/approval_manager/manager.py": self._approval_manager_manager_template(),
            "core/tests/test_approval_manager.py": self._approval_manager_tests_template(),
        }

    def _event_ledger_sqlite_template(self) -> str:
        return self._dedent_block(
            """
            from __future__ import annotations

            import hashlib
            import json
            import os
            import sqlite3
            import uuid
            from datetime import datetime, timezone
            from typing import Any, Dict, List, Optional

            from .event import LedgerEvent
            from .ledger import EventLedger

            MAX_PAYLOAD_BYTES = 65535
            REDACTION_DENYLIST = {
                "access_token",
                "refresh_token",
                "api_key",
                "authorization",
                "password",
                "secret",
                "token",
            }


            def default_event_ledger_db_path() -> str:
                explicit = os.getenv("GENESIS_EVENT_LEDGER_DB_PATH")
                if explicit:
                    return os.path.expanduser(explicit)
                core_dir = os.getenv("GENESIS_CORE_DIR")
                if core_dir:
                    return os.path.join(os.path.expanduser(core_dir), "events.db")
                genesis_home = os.getenv("GENESIS_HOME", "~/.genesis")
                return os.path.join(os.path.expanduser(genesis_home), "core", "events.db")


            def _utc_now_iso() -> str:
                return datetime.now(timezone.utc).isoformat()


            def _sha256_text(value: str) -> str:
                return hashlib.sha256(value.encode("utf-8")).hexdigest()


            def _redact_value(value: Any) -> Any:
                if isinstance(value, dict):
                    out: Dict[str, Any] = {}
                    for key, item in value.items():
                        if str(key).lower() in REDACTION_DENYLIST:
                            out[key] = "[REDACTED]"
                        else:
                            out[key] = _redact_value(item)
                    return out
                if isinstance(value, list):
                    return [_redact_value(item) for item in value]
                return value


            def canonicalize_payload(payload: Dict[str, Any]) -> str:
                redacted = _redact_value(payload)
                canonical = json.dumps(redacted, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                size = len(canonical.encode("utf-8"))
                if size > MAX_PAYLOAD_BYTES:
                    raise ValueError(f"Payload exceeds {MAX_PAYLOAD_BYTES} bytes after canonicalization/redaction.")
                return canonical


            class SqliteEventLedger(EventLedger):
                def __init__(self, db_path: Optional[str] = None):
                    self.db_path = os.path.expanduser(db_path or default_event_ledger_db_path())
                    os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
                    self._bootstrap_schema()

                def _connect(self) -> sqlite3.Connection:
                    conn = sqlite3.connect(self.db_path)
                    conn.row_factory = sqlite3.Row
                    return conn

                def _bootstrap_schema(self) -> None:
                    with self._connect() as conn:
                        conn.execute(
                            \"\"\"
                            CREATE TABLE IF NOT EXISTS events (
                                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                                event_id TEXT NOT NULL UNIQUE,
                                timestamp TEXT NOT NULL,
                                event_type TEXT NOT NULL,
                                payload_canonical_json TEXT NOT NULL,
                                payload_hash TEXT NOT NULL,
                                prev_hash TEXT NOT NULL,
                                event_hash TEXT NOT NULL UNIQUE,
                                metadata_json TEXT
                            )
                            \"\"\"
                        )
                        conn.execute(
                            "CREATE INDEX IF NOT EXISTS idx_events_event_type_seq ON events(event_type, seq DESC)"
                        )
                        conn.execute("CREATE INDEX IF NOT EXISTS idx_events_timestamp ON events(timestamp)")
                        conn.commit()

                def append(
                    self,
                    *,
                    event_type: str,
                    payload: Dict[str, Any],
                    timestamp: Optional[str] = None,
                    event_id: Optional[str] = None,
                ) -> LedgerEvent:
                    if not event_type or not isinstance(event_type, str):
                        raise ValueError("event_type must be a non-empty string.")
                    ts = timestamp or _utc_now_iso()
                    eid = event_id or str(uuid.uuid4())
                    canonical = canonicalize_payload(payload)
                    payload_hash = _sha256_text(canonical)

                    with self._connect() as conn:
                        prev_row = conn.execute(
                            "SELECT event_hash FROM events ORDER BY seq DESC LIMIT 1"
                        ).fetchone()
                        prev_hash = str(prev_row["event_hash"]) if prev_row else ""
                        chain_material = "|".join([prev_hash, eid, ts, event_type, payload_hash])
                        event_hash = _sha256_text(chain_material)
                        conn.execute(
                            \"\"\"
                            INSERT INTO events (
                                event_id, timestamp, event_type,
                                payload_canonical_json, payload_hash, prev_hash, event_hash, metadata_json
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL)
                            \"\"\",
                            (eid, ts, event_type, canonical, payload_hash, prev_hash, event_hash),
                        )
                        row = conn.execute(
                            "SELECT * FROM events WHERE event_id = ?",
                            (eid,),
                        ).fetchone()
                        conn.commit()
                    if row is None:
                        raise RuntimeError("Failed to read appended event.")
                    return self._row_to_event(row)

                def get(self, event_id: str) -> Optional[LedgerEvent]:
                    with self._connect() as conn:
                        row = conn.execute(
                            "SELECT * FROM events WHERE event_id = ?",
                            (event_id,),
                        ).fetchone()
                    return self._row_to_event(row) if row is not None else None

                def query(self, *, event_type: Optional[str] = None, limit: int = 100) -> List[LedgerEvent]:
                    if limit <= 0:
                        return []
                    sql = "SELECT * FROM events"
                    params: List[Any] = []
                    if event_type:
                        sql += " WHERE event_type = ?"
                        params.append(event_type)
                    sql += " ORDER BY seq DESC LIMIT ?"
                    params.append(int(limit))
                    with self._connect() as conn:
                        rows = conn.execute(sql, params).fetchall()
                    return [self._row_to_event(row) for row in rows]

                def _row_to_event(self, row: sqlite3.Row) -> LedgerEvent:
                    payload = json.loads(str(row["payload_canonical_json"]))
                    return LedgerEvent(
                        seq=int(row["seq"]),
                        event_id=str(row["event_id"]),
                        timestamp=str(row["timestamp"]),
                        event_type=str(row["event_type"]),
                        payload=payload,
                        payload_canonical_json=str(row["payload_canonical_json"]),
                        payload_hash=str(row["payload_hash"]),
                        prev_hash=str(row["prev_hash"]),
                        event_hash=str(row["event_hash"]),
                        metadata_json=str(row["metadata_json"]) if row["metadata_json"] is not None else None,
                    )
            """
        )

    def _action_registry_registry_template(self) -> str:
        return self._dedent_block(
            """
            from __future__ import annotations

            from dataclasses import MISSING, dataclass, fields, is_dataclass
            from typing import Any, Dict, List, Optional, Type, Union, get_args, get_origin, get_type_hints

            from .action_types import ActionRisk
            from .schemas import (
                CreateCalendarEventInput,
                DraftMessageInput,
                DraftPlanInput,
                LedgerQueryInput,
                PostSocialInput,
                SendFileInput,
                SendMessageInput,
                SummarizeEventsInput,
            )


            @dataclass(frozen=True)
            class ActionSpec:
                name: str
                risk: ActionRisk
                description: str
                input_type: Type[Any]
                version: int = 1


            class UnknownActionError(KeyError):
                pass


            class ValidationError(ValueError):
                pass


            class ActionRegistry:
                def __init__(self, *, register_builtins: bool = True):
                    self._specs: Dict[str, ActionSpec] = {}
                    if register_builtins:
                        self._register_builtins()

                def register(self, spec: ActionSpec) -> None:
                    if not isinstance(spec, ActionSpec):
                        raise ValidationError("spec must be an ActionSpec instance.")
                    if not spec.name or not isinstance(spec.name, str):
                        raise ValidationError("ActionSpec.name must be a non-empty string.")
                    if not isinstance(spec.risk, ActionRisk):
                        raise ValidationError(f"ActionSpec.risk must be ActionRisk for {spec.name}.")
                    if not is_dataclass(spec.input_type):
                        raise ValidationError(f"ActionSpec.input_type must be a dataclass type for {spec.name}.")
                    if spec.name in self._specs:
                        raise ValidationError(f"Action already registered: {spec.name}")
                    self._specs[spec.name] = spec

                def get(self, name: str) -> ActionSpec:
                    spec = self._specs.get(name)
                    if spec is None:
                        raise UnknownActionError(f"Unknown action: {name}")
                    return spec

                def validate(self, name: str, payload_dict: Dict[str, Any]) -> Any:
                    if not isinstance(payload_dict, dict):
                        raise ValidationError(f"Payload for action `{name}` must be a dict.")
                    spec = self.get(name)
                    return self._validate_dataclass(spec.input_type, payload_dict, action_name=name)

                def _register_builtins(self) -> None:
                    self.register(
                        ActionSpec(
                            name="draft_message",
                            risk=ActionRisk.GREEN,
                            description="Create a message draft without sending it.",
                            input_type=DraftMessageInput,
                        )
                    )
                    self.register(
                        ActionSpec(
                            name="draft_plan",
                            risk=ActionRisk.GREEN,
                            description="Draft a plan/checklist for user review.",
                            input_type=DraftPlanInput,
                        )
                    )
                    self.register(
                        ActionSpec(
                            name="summarize_events",
                            risk=ActionRisk.GREEN,
                            description="Summarize event ledger entries for a user.",
                            input_type=SummarizeEventsInput,
                        )
                    )
                    self.register(
                        ActionSpec(
                            name="ledger_query",
                            risk=ActionRisk.YELLOW,
                            description="Query event ledger records (read-only preparatory action).",
                            input_type=LedgerQueryInput,
                        )
                    )
                    self.register(
                        ActionSpec(
                            name="send_message",
                            risk=ActionRisk.RED,
                            description="Send a real message to an external channel.",
                            input_type=SendMessageInput,
                        )
                    )
                    self.register(
                        ActionSpec(
                            name="create_calendar_event",
                            risk=ActionRisk.RED,
                            description="Create a calendar event.",
                            input_type=CreateCalendarEventInput,
                        )
                    )
                    self.register(
                        ActionSpec(
                            name="send_file",
                            risk=ActionRisk.RED,
                            description="Send a file attachment.",
                            input_type=SendFileInput,
                        )
                    )
                    self.register(
                        ActionSpec(
                            name="post_social",
                            risk=ActionRisk.RED,
                            description="Publish a social post.",
                            input_type=PostSocialInput,
                        )
                    )

                def _validate_dataclass(self, cls: Type[Any], payload: Dict[str, Any], *, action_name: str) -> Any:
                    if not is_dataclass(cls):
                        raise ValidationError(f"Action `{action_name}` input type is not a dataclass.")
                    type_hints = get_type_hints(cls)
                    allowed_fields = {field.name for field in fields(cls)}
                    extras = sorted(set(payload.keys()) - allowed_fields)
                    if extras:
                        raise ValidationError(
                            f"Action `{action_name}` payload contains unexpected field(s): {', '.join(extras)}"
                        )

                    values: Dict[str, Any] = {}
                    for field in fields(cls):
                        field_name = field.name
                        if field_name not in payload:
                            if field.default is not MISSING:
                                values[field_name] = field.default
                                continue
                            if getattr(field, "default_factory", MISSING) is not MISSING:  # type: ignore[attr-defined]
                                values[field_name] = field.default_factory()  # type: ignore[misc]
                                continue
                            raise ValidationError(
                                f"Action `{action_name}` missing required field `{field_name}`."
                            )
                        values[field_name] = self._validate_value_type(
                            payload[field_name],
                            type_hints.get(field_name, field.type),
                            action_name=action_name,
                            field_name=field_name,
                        )
                    try:
                        return cls(**values)
                    except TypeError as error:
                        raise ValidationError(f"Action `{action_name}` payload validation failed: {error}") from error

                def _validate_value_type(
                    self,
                    value: Any,
                    annotation: Any,
                    *,
                    action_name: str,
                    field_name: str,
                ) -> Any:
                    origin = get_origin(annotation)
                    args = get_args(annotation)

                    if annotation is Any:
                        return value

                    if origin is Union:
                        non_none = [arg for arg in args if arg is not type(None)]
                        allows_none = len(non_none) != len(args)
                        if value is None:
                            if allows_none:
                                return None
                            raise ValidationError(
                                f"Action `{action_name}` field `{field_name}` does not allow null."
                            )
                        last_error: Optional[Exception] = None
                        for option in non_none:
                            try:
                                return self._validate_value_type(
                                    value, option, action_name=action_name, field_name=field_name
                                )
                            except ValidationError as error:
                                last_error = error
                                continue
                        raise ValidationError(
                            f"Action `{action_name}` field `{field_name}` has invalid type."
                        ) from last_error

                    if origin in (list, List):
                        if not isinstance(value, list):
                            raise ValidationError(
                                f"Action `{action_name}` field `{field_name}` must be a list."
                            )
                        item_type = args[0] if args else Any
                        return [
                            self._validate_value_type(
                                item,
                                item_type,
                                action_name=action_name,
                                field_name=f"{field_name}[{idx}]",
                            )
                            for idx, item in enumerate(value)
                        ]

                    if annotation in (str, int, bool, float):
                        if not isinstance(value, annotation):
                            expected = getattr(annotation, "__name__", str(annotation))
                            actual = type(value).__name__
                            raise ValidationError(
                                f"Action `{action_name}` field `{field_name}` must be {expected}, got {actual}."
                            )
                        return value

                    if is_dataclass(annotation):
                        if not isinstance(value, dict):
                            raise ValidationError(
                                f"Action `{action_name}` field `{field_name}` must be an object."
                            )
                        return self._validate_dataclass(annotation, value, action_name=action_name)

                    # Fallback strict isinstance for other concrete types.
                    if isinstance(annotation, type):
                        if not isinstance(value, annotation):
                            raise ValidationError(
                                f"Action `{action_name}` field `{field_name}` has invalid type."
                            )
                        return value

                    return value
            """
        )

    def _action_registry_tests_template(self) -> str:
        return self._dedent_block(
            """
            import unittest

            from core.action_registry import ActionRegistry, ActionRisk, DraftPlanInput, UnknownActionError, ValidationError


            class ActionRegistryTests(unittest.TestCase):
                def test_unknown_action_rejected(self):
                    registry = ActionRegistry()
                    with self.assertRaises(UnknownActionError):
                        registry.validate("does_not_exist", {})

                def test_valid_payload_returns_typed_instance(self):
                    registry = ActionRegistry()
                    payload = {"title": "Phase 2", "steps": ["Implement", "Test", "Report"]}
                    result = registry.validate("draft_plan", payload)
                    self.assertIsInstance(result, DraftPlanInput)
                    self.assertEqual(result.title, "Phase 2")
                    self.assertEqual(result.steps[0], "Implement")

                def test_missing_field_rejected(self):
                    registry = ActionRegistry()
                    with self.assertRaises(ValidationError) as ctx:
                        registry.validate("send_message", {"content": "hello"})
                    self.assertIn("missing required field `channel`", str(ctx.exception))

                def test_wrong_type_rejected(self):
                    registry = ActionRegistry()
                    with self.assertRaises(ValidationError) as ctx:
                        registry.validate("draft_plan", {"title": "x", "steps": "not-a-list"})
                    self.assertIn("steps", str(ctx.exception))

                    with self.assertRaises(ValidationError) as ctx2:
                        registry.validate("draft_plan", {"title": "x", "steps": ["ok", 123]})
                    self.assertIn("steps[1]", str(ctx2.exception))

                def test_risk_tiers_are_correct(self):
                    registry = ActionRegistry()
                    self.assertEqual(registry.get("draft_message").risk, ActionRisk.GREEN)
                    self.assertEqual(registry.get("ledger_query").risk, ActionRisk.YELLOW)
                    self.assertEqual(registry.get("send_file").risk, ActionRisk.RED)
                    self.assertEqual(registry.get("post_social").risk, ActionRisk.RED)


            if __name__ == "__main__":
                unittest.main()
            """
        )

    def _approval_manager_manager_template(self) -> str:
        return self._dedent_block(
            """
            from __future__ import annotations

            import hashlib
            import json
            import uuid
            from dataclasses import dataclass
            from datetime import datetime, timedelta, timezone
            from typing import Any, Dict, Optional

            STATUS_PENDING = "PENDING"
            STATUS_GRANTED = "GRANTED"
            STATUS_DENIED = "DENIED"
            STATUS_EXPIRED = "EXPIRED"


            def _utc_now() -> datetime:
                return datetime.now(timezone.utc)


            def _iso(dt: datetime) -> str:
                return dt.isoformat()


            def _canonical_payload(payload: Dict[str, Any]) -> str:
                return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


            def _payload_hash(payload: Dict[str, Any]) -> str:
                return hashlib.sha256(_canonical_payload(payload).encode("utf-8")).hexdigest()


            @dataclass
            class ApprovalRequest:
                approval_id: str
                created_at: str
                expires_at: str
                action_name: str
                payload_hash: str
                correlation_id: str
                status: str = STATUS_PENDING


            class ApprovalManager:
                def __init__(self):
                    self._requests: Dict[str, ApprovalRequest] = {}

                def create_request(
                    self,
                    action_name: str,
                    payload: Dict[str, Any],
                    ttl_seconds: int = 300,
                    correlation_id: Optional[str] = None,
                ) -> ApprovalRequest:
                    now = _utc_now()
                    expires = now + timedelta(seconds=max(1, int(ttl_seconds)))
                    req = ApprovalRequest(
                        approval_id=str(uuid.uuid4()),
                        created_at=_iso(now),
                        expires_at=_iso(expires),
                        action_name=str(action_name),
                        payload_hash=_payload_hash(payload),
                        correlation_id=str(correlation_id or ""),
                        status=STATUS_PENDING,
                    )
                    self._requests[req.approval_id] = req
                    return req

                def grant(self, approval_id: str) -> bool:
                    req = self._requests.get(approval_id)
                    if req is None:
                        return False
                    self._expire_if_needed(req)
                    if req.status != STATUS_PENDING:
                        return False
                    req.status = STATUS_GRANTED
                    return True

                def deny(self, approval_id: str) -> bool:
                    req = self._requests.get(approval_id)
                    if req is None:
                        return False
                    self._expire_if_needed(req)
                    if req.status != STATUS_PENDING:
                        return False
                    req.status = STATUS_DENIED
                    return True

                def verify(self, approval_id: str, action_name: str, payload: Dict[str, Any]) -> bool:
                    req = self._requests.get(approval_id)
                    if req is None:
                        return False
                    self._expire_if_needed(req)
                    if req.status != STATUS_GRANTED:
                        return False
                    if req.action_name != str(action_name):
                        return False
                    if req.payload_hash != _payload_hash(payload):
                        return False
                    return True

                def _expire_if_needed(self, req: ApprovalRequest) -> None:
                    if req.status not in {STATUS_PENDING, STATUS_GRANTED}:
                        return
                    try:
                        expires = datetime.fromisoformat(req.expires_at)
                    except ValueError:
                        req.status = STATUS_EXPIRED
                        return
                    if _utc_now() >= expires:
                        req.status = STATUS_EXPIRED
            """
        )

    def _approval_manager_tests_template(self) -> str:
        return self._dedent_block(
            """
            import time
            import unittest

            from core.approval_manager import ApprovalManager


            class ApprovalManagerTests(unittest.TestCase):
                def test_token_expires(self):
                    manager = ApprovalManager()
                    req = manager.create_request("send_message", {"content": "hi"}, ttl_seconds=1)
                    time.sleep(1.1)
                    self.assertFalse(manager.verify(req.approval_id, "send_message", {"content": "hi"}))

                def test_payload_mismatch_rejected(self):
                    manager = ApprovalManager()
                    req = manager.create_request("send_message", {"content": "hi"})
                    self.assertTrue(manager.grant(req.approval_id))
                    self.assertFalse(manager.verify(req.approval_id, "send_message", {"content": "bye"}))

                def test_correct_grant_accepted(self):
                    manager = ApprovalManager()
                    payload = {"content": "hello"}
                    req = manager.create_request("send_message", payload, correlation_id="c1")
                    self.assertTrue(manager.grant(req.approval_id))
                    self.assertTrue(manager.verify(req.approval_id, "send_message", payload))

                def test_deny_rejects(self):
                    manager = ApprovalManager()
                    payload = {"content": "hello"}
                    req = manager.create_request("send_message", payload)
                    self.assertTrue(manager.deny(req.approval_id))
                    self.assertFalse(manager.verify(req.approval_id, "send_message", payload))


            if __name__ == "__main__":
                unittest.main()
            """
        )

    def _event_ledger_tests_template(self) -> str:
        return self._dedent_block(
            """
            import os
            import shutil
            import tempfile
            import unittest

            from core.event_ledger.sqlite_ledger import MAX_PAYLOAD_BYTES, SqliteEventLedger, default_event_ledger_db_path


            class EventLedgerTests(unittest.TestCase):
                def test_default_path_uses_env_overrides(self):
                    original = os.environ.get("GENESIS_EVENT_LEDGER_DB_PATH")
                    try:
                        os.environ["GENESIS_EVENT_LEDGER_DB_PATH"] = "~/custom-events.db"
                        self.assertTrue(default_event_ledger_db_path().endswith("custom-events.db"))
                    finally:
                        if original is None:
                            os.environ.pop("GENESIS_EVENT_LEDGER_DB_PATH", None)
                        else:
                            os.environ["GENESIS_EVENT_LEDGER_DB_PATH"] = original

                def test_bootstrap_append_get_query_and_hash_chain(self):
                    with tempfile.TemporaryDirectory() as temp_dir:
                        db_path = os.path.join(temp_dir, "events.db")
                        ledger = SqliteEventLedger(db_path=db_path)
                        ledger._bootstrap_schema()  # idempotent bootstrap
                        first = ledger.append(
                            event_type="message_received",
                            payload={"text": "hello", "access_token": "secret-1"},
                            timestamp="2026-02-23T00:00:00+00:00",
                            event_id="e1",
                        )
                        second = ledger.append(
                            event_type="message_received",
                            payload={"text": "world", "nested": {"password": "secret-2"}},
                            timestamp="2026-02-23T00:00:01+00:00",
                            event_id="e2",
                        )
                        fetched = ledger.get("e1")
                        self.assertIsNotNone(fetched)
                        self.assertEqual(fetched.event_id, "e1")
                        self.assertEqual(fetched.payload["access_token"], "[REDACTED]")
                        self.assertEqual(second.prev_hash, first.event_hash)

                        results = ledger.query(event_type="message_received", limit=10)
                        self.assertEqual(len(results), 2)
                        self.assertEqual(results[0].event_id, "e2")

                def test_payload_size_limit_enforced(self):
                    with tempfile.TemporaryDirectory() as temp_dir:
                        ledger = SqliteEventLedger(db_path=os.path.join(temp_dir, "events.db"))
                        too_large = "x" * (MAX_PAYLOAD_BYTES + 10)
                        with self.assertRaises(ValueError):
                            ledger.append(event_type="big_payload", payload={"blob": too_large})


            if __name__ == "__main__":
                unittest.main()
            """
        )

    def _deterministic_fallback_file_content(self, *, task: str, rel_path: str) -> str:
        rel_path = rel_path.replace("\\", "/")
        ext = os.path.splitext(rel_path)[1].lower()
        base = os.path.basename(rel_path)
        task_summary = self._single_line_task_summary(task)
        if ext == ".md":
            title = base.rsplit(".", 1)[0].replace("_", " ").replace("-", " ").title() or "Document"
            return self._dedent_block(
                f"""
                # {title}

                Generated by Genesis Dev Agent deterministic fallback.

                Task:
                - {task_summary}

                Notes:
                - This file was created because structured JSON patch generation failed.
                - Replace with a richer implementation via `/dev patch` when LLM structured output is available.
                """
            )
        if ext == ".py":
            module_name = base.rsplit(".", 1)[0]
            if rel_path.startswith("core/tests/test_"):
                class_name = "".join(part.capitalize() for part in re.split(r"[^A-Za-z0-9]+", module_name) if part) or "Placeholder"
                return self._dedent_block(
                    f"""
                    import unittest


                    class {class_name}PlaceholderTests(unittest.TestCase):
                        @unittest.skip("Generated fallback placeholder test for unresolved task")
                        def test_placeholder(self):
                            self.assertTrue(True)


                    if __name__ == "__main__":
                        unittest.main()
                    """
                )
            return self._dedent_block(
                f'''
                """Deterministic fallback module for {rel_path}."""

                # Generated by Genesis Dev Agent fallback because the LLM did not return JSON edits.
                # Task: {task_summary}

                def placeholder_{re.sub(r"[^a-zA-Z0-9_]", "_", module_name) or "module"}() -> str:
                    return "TODO: implement {rel_path}"
                '''
            )
        if ext == ".json":
            return "{\n  \"generated_by\": \"genesis-dev-agent-fallback\",\n  \"task\": " + json.dumps(task) + "\n}\n"
        return self._dedent_block(
            f"""
            Generated by Genesis Dev Agent deterministic fallback.
            Task: {task_summary}
            Target: {rel_path}
            """
        )

    def _single_line_task_summary(self, task: str, *, max_chars: int = 220) -> str:
        lines = [line.strip() for line in (task or "").splitlines() if line.strip()]
        if not lines:
            return "(no task)"
        summary = lines[0]
        if len(lines) > 1:
            summary += f" (+{len(lines)-1} more lines)"
        if len(summary) > max_chars:
            summary = summary[:max_chars] + "..."
        return summary

    def _validate_python_write_ops(self, ops: List[FileOp]) -> None:
        for op in ops:
            if op.type != "write":
                continue
            if not op.path.endswith(".py"):
                continue
            content = op.content or ""
            try:
                compile(content, op.path, "exec")
            except SyntaxError as error:
                raise ValueError(f"Fallback generated invalid Python for {op.path}: {error.msg} (line {error.lineno})") from error

    def _ensure_staging_directory(self, *, staging_root: str, rel_dir: str) -> None:
        normalized = self._validate_and_normalize_edit_path(rel_dir)
        if not any(normalized == root or normalized.startswith(root + "/") for root in DEFAULT_STAGING_ROOTS):
            raise ValueError(f"Directory target outside staging roots: {rel_dir}")
        abs_target = os.path.abspath(os.path.join(staging_root, normalized))
        base = os.path.abspath(staging_root)
        if os.path.commonpath([base, abs_target]) != base:
            raise ValueError(f"Directory target escapes staging root: {rel_dir}")
        os.makedirs(abs_target, exist_ok=True)

    def _write_llm_raw_response_debug_file(
        self,
        *,
        workspace_root: str,
        patch_id: str,
        diagnostics: Dict[str, Any],
    ) -> Optional[str]:
        attempts = diagnostics.get("_raw_attempts") or []
        if not attempts:
            return None
        lines = [f"patch_id: {patch_id}"]
        for item in attempts:
            attempt_name = str(item.get("attempt", "unknown"))
            raw_text = str(item.get("text") or "")
            redacted = self._redact_debug_text(raw_text)
            if len(redacted) > 10000:
                redacted = redacted[:10000] + "\n...[truncated]\n"
            lines.append(f"\n=== {attempt_name} ===\n")
            lines.append(redacted)
        os.makedirs(workspace_root, exist_ok=True)
        file_path = os.path.join(workspace_root, "llm_raw_response.txt")
        with open(file_path, "w", encoding="utf-8") as file_obj:
            file_obj.write("\n".join(lines).rstrip() + "\n")
        return os.path.relpath(file_path, self.repo_root).replace("\\", "/")

    def _redact_debug_text(self, text: str) -> str:
        redacted = text or ""
        patterns = [
            (r"(?i)(authorization\\s*[:=]\\s*bearer\\s+)[^\\s\"']+", r"\\1[REDACTED]"),
            (r"\\bsk-[A-Za-z0-9\\-_]+\\b", "[REDACTED_OPENAI_KEY]"),
            (r"(?i)(refresh_token\\s*[:=]\\s*[\"']?)[^\"'\\s]+", r"\\1[REDACTED]"),
            (r"(?i)(access_token\\s*[:=]\\s*[\"']?)[^\"'\\s]+", r"\\1[REDACTED]"),
        ]
        for pattern, replacement in patterns:
            redacted = re.sub(pattern, replacement, redacted)
        return redacted

    def _dedent_block(self, text: str) -> str:
        body = textwrap.dedent(text).lstrip("\n")
        if not body.endswith("\n"):
            body += "\n"
        return body

    def _format_patch_failure_diagnostics(self, diagnostics: Dict[str, Any]) -> str:
        lines = [
            "diagnostics:",
            f"- json_extraction_succeeded: {bool(diagnostics.get('json_extraction_succeeded'))}",
            f"- schema_detected: {diagnostics.get('schema_detected', 'unknown')}",
            f"- normalized_ops_count: {diagnostics.get('normalized_ops_count', 0)}",
        ]
        lines.append(f"- fallback_used: {bool(diagnostics.get('fallback_used'))}")
        derived = diagnostics.get("derived_targets") or []
        lines.append("- derived_targets:")
        if derived:
            lines.extend([f"  - {path}" for path in derived[:12]])
            if len(derived) > 12:
                lines.append(f"  - ... (+{len(derived)-12} more)")
        else:
            lines.append("  - (none)")
        fallback_targets = diagnostics.get("fallback_file_targets") or []
        lines.append("- fallback_file_targets:")
        if fallback_targets:
            lines.extend([f"  - {path}" for path in fallback_targets[:12]])
            if len(fallback_targets) > 12:
                lines.append(f"  - ... (+{len(fallback_targets)-12} more)")
        else:
            lines.append("  - (none)")
        if diagnostics.get("retry_used"):
            lines.append("- retry_used: true")
        errors = diagnostics.get("errors") or []
        if errors:
            lines.append("- errors:")
            lines.extend([f"  - {err}" for err in errors[:8]])
        return "\n".join(lines)

    def _format_patch_success_diagnostics(self, diagnostics: Dict[str, Any]) -> str:
        lines = [
            f"- json_extraction_succeeded: {bool(diagnostics.get('json_extraction_succeeded'))}",
            f"- schema_detected: {diagnostics.get('schema_detected', 'unknown')}",
            f"- normalized_ops_count: {diagnostics.get('normalized_ops_count', 0)}",
            f"- fallback_used: {bool(diagnostics.get('fallback_used'))}",
        ]
        derived = diagnostics.get("derived_targets") or []
        if derived:
            lines.append("- derived_targets:")
            lines.extend([f"  - {path}" for path in derived[:6]])
            if len(derived) > 6:
                lines.append(f"  - ... (+{len(derived)-6} more)")
        fallback_targets = diagnostics.get("fallback_file_targets") or []
        if fallback_targets:
            lines.append("- fallback_file_targets:")
            lines.extend([f"  - {path}" for path in fallback_targets[:6]])
            if len(fallback_targets) > 6:
                lines.append(f"  - ... (+{len(fallback_targets)-6} more)")
        if diagnostics.get("retry_used"):
            lines.append("- retry_used: true")
        return "\n".join(lines)

    def _generate_plan_text(self, task: str) -> str:
        role_prompt = self._load_dev_role_prompt()
        if self.llm_generate is None:
            return self._fallback_plan(task)
        prompt = (
            "Create a concise implementation plan for the Genesis Dev Agent workspace task.\n"
            "Constraints:\n"
            "- Prefer changes under core/\n"
            "- Do not break genesis run/configure\n"
            "- Plan should follow: Plan -> Patch -> Test -> Report -> Await Apply\n\n"
            f"Task: {task}\n\n"
            "Return a numbered plan only."
        )
        response = self._dev_llm_generate(
            stage="plan_text",
            role_prompt=role_prompt,
            prompt=prompt,
            patch_id=None,
            task=task,
        )
        response = (response or "").strip()
        if not response or response.lower().startswith("error calling llm"):
            return self._fallback_plan(task)
        return response

    def _generate_patch_text(
        self,
        *,
        task: str,
        patch_id: str,
        plan_text: str,
        target_paths: Optional[List[str]] = None,
    ) -> str:
        role_prompt = self._load_dev_role_prompt()
        if self.llm_generate is None:
            return self._build_fallback_proposal_patch(
                patch_id=patch_id,
                task=task,
                plan_text=plan_text,
                raw_output="LLM backend unavailable for patch generation.",
                error="No LLM backend",
            )

        context_tree = "\n".join(self.toolbox.list_core_tree(max_entries=200))
        git_status = self.toolbox.git_status()
        git_diff_stat = self.toolbox.git_diff_stat()
        target_paths = list(target_paths or [])
        target_block = "\n".join(f"- {path}" for path in target_paths) if target_paths else "- (none)"
        prompt = (
            "Generate a unified diff patch (git-style unified diff) for the requested task.\n"
            "Non-negotiable constraints:\n"
            "- Prefer implementing under core/\n"
            "- No binary files\n"
            "- Do not include secrets or tokens\n"
            "- Do not silently modify files outside core/ unless explicitly required by the task\n"
            "- Output ONLY the unified diff patch, no commentary\n\n"
            "Target paths (must affect at least one target):\n"
            f"{target_block}\n\n"
            f"Task: {task}\n"
            f"patch_id: {patch_id}\n\n"
            f"Plan:\n{plan_text}\n\n"
            "Core tree snapshot:\n"
            f"{context_tree}\n\n"
            "Git status (read-only):\n"
            f"{git_status}\n\n"
            "Git diff --stat (read-only):\n"
            f"{git_diff_stat}\n"
        )
        raw = self._dev_llm_generate(
            stage="unified_diff_fallback",
            role_prompt=role_prompt,
            prompt=prompt,
            patch_id=patch_id,
            task=task,
        )
        return self._extract_diff_text(raw)

    def _extract_diff_text(self, raw: Optional[str]) -> str:
        text = (raw or "").strip()
        if not text:
            return ""
        if text.startswith("```diff"):
            text = text[7:]
            if text.endswith("```"):
                text = text[:-3]
            return text.strip() + "\n"
        if text.startswith("```"):
            lines = text.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            return "\n".join(lines).strip() + "\n"
        return text if text.endswith("\n") else text + "\n"

    def _build_fallback_proposal_patch(
        self,
        *,
        patch_id: str,
        task: str,
        plan_text: str,
        raw_output: str,
        error: str,
    ) -> str:
        rel_path = f"core/docs/patch_proposals/{patch_id}.md"
        content = (
            f"# Dev Agent Patch Proposal Fallback ({patch_id})\n\n"
            f"Task: {task}\n\n"
            "Reason fallback patch was generated:\n"
            f"- {error}\n\n"
            "Plan:\n"
            f"{plan_text}\n\n"
            "Raw Dev Agent output (verbatim, for manual review):\n\n"
            "```text\n"
            f"{(raw_output or '').rstrip()}\n"
            "```\n"
        )
        return self._make_add_file_diff(rel_path, content)

    def _make_add_file_diff(self, repo_rel_path: str, content: str) -> str:
        content = content.replace("\r\n", "\n")
        lines = content.splitlines(keepends=True)
        if not lines:
            lines = ["\n"]
        diff_lines = [
            f"diff --git a/{repo_rel_path} b/{repo_rel_path}\n",
            "new file mode 100644\n",
            "index 0000000..1111111\n",
            "--- /dev/null\n",
            f"+++ b/{repo_rel_path}\n",
            f"@@ -0,0 +1,{len(lines)} @@\n",
        ]
        for line in lines:
            diff_lines.append("+" + line)
        return "".join(diff_lines)

    def _load_dev_role_prompt(self) -> str:
        if self.role_loader is None:
            return self._default_dev_role_prompt()
        role_prompt = self.role_loader("dev_agent")
        if not role_prompt or "Error: Role" in role_prompt:
            return self._default_dev_role_prompt()
        return role_prompt

    def _default_dev_role_prompt(self) -> str:
        return (
            "You are GenesisDevAgent. Mission: build Genesis backbone safely under core/. "
            "Follow Plan -> Patch -> Test -> Report -> Await Apply. Do not output secrets."
        )

    def _fallback_plan(self, task: str) -> str:
        return (
            "1. Review relevant files and constraints for the task.\n"
            "2. Implement changes under core/ first; avoid runtime changes unless required.\n"
            "3. Generate a unified diff patch and save it for approval.\n"
            "4. Run core tests (unittest discover and optional pytest).\n"
            "5. Report patch summary, test results, and await APPLY/ABORT."
        )

    def _dev_llm_generate(
        self,
        *,
        stage: str,
        role_prompt: str,
        prompt: str,
        patch_id: Optional[str],
        task: Optional[str],
    ) -> str:
        if self.llm_generate is None:
            raise RuntimeError("LLM backend unavailable.")
        correlation_id = uuid.uuid4().hex[:12]
        started_at = time.time()
        self._obs_log(
            event_type="dev_agent_llm_stage_started",
            status="start",
            patch_id=patch_id,
            stage=stage,
            correlation_id=correlation_id,
            prompt_text=task or prompt[:500],
            metadata={"prompt_chars": len(prompt), "role_chars": len(role_prompt)},
        )
        try:
            response = self.llm_generate(role_prompt, prompt)
            self._obs_log(
                event_type="dev_agent_llm_stage_completed",
                status="ok",
                patch_id=patch_id,
                stage=stage,
                correlation_id=correlation_id,
                duration_ms=int((time.time() - started_at) * 1000),
                response_text=(response or "")[:2000],
            )
            return response
        except Exception as error:
            self._obs_log(
                event_type="dev_agent_llm_stage_failed",
                status="error",
                patch_id=patch_id,
                stage=stage,
                correlation_id=correlation_id,
                duration_ms=int((time.time() - started_at) * 1000),
                error_text=str(error),
            )
            raise

    def _obs_log(
        self,
        *,
        event_type: str,
        status: str,
        patch_id: Optional[str] = None,
        chat_id: Optional[int] = None,
        user_id: Optional[int] = None,
        stage: Optional[str] = None,
        correlation_id: Optional[str] = None,
        duration_ms: Optional[int] = None,
        prompt_text: Optional[str] = None,
        response_text: Optional[str] = None,
        error_text: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        if self.observability is None:
            return
        self.observability.log_event(
            source="dev_agent",
            event_type=event_type,
            status=status,
            agent="GenesisDevAgent",
            stage=stage,
            patch_id=patch_id,
            chat_id=chat_id,
            user_id=user_id,
            correlation_id=correlation_id,
            duration_ms=duration_ms,
            prompt_text=prompt_text,
            response_text=response_text,
            error_text=error_text,
            metadata=metadata or {},
        )

    def _load_state(self) -> Dict[str, Any]:
        default = {
            "version": DEV_AGENT_STATE_VERSION,
            "last_plan": None,
            "patch_queue": [],
            "pending_apply_confirmations": {},
        }
        if not os.path.exists(self.state_path):
            return default
        try:
            with open(self.state_path, "r", encoding="utf-8") as file_obj:
                parsed = json.load(file_obj)
            if not isinstance(parsed, dict):
                return default
            default.update({k: parsed.get(k, v) for k, v in default.items()})
            if not isinstance(default.get("patch_queue"), list):
                default["patch_queue"] = []
            if not isinstance(default.get("pending_apply_confirmations"), dict):
                default["pending_apply_confirmations"] = {}
            return default
        except (OSError, json.JSONDecodeError):
            return default

    def _save_state(self):
        tmp_path = f"{self.state_path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as file_obj:
            json.dump(self.state, file_obj, indent=2)
        os.replace(tmp_path, self.state_path)

    def _upsert_patch_record(self, record: Dict[str, Any]):
        queue = self.state.setdefault("patch_queue", [])
        patch_id = record.get("patch_id")
        for idx, item in enumerate(queue):
            if item.get("patch_id") == patch_id:
                merged = dict(item)
                merged.update(record)
                queue[idx] = merged
                return
        queue.append(record)
        if len(queue) > 100:
            del queue[:-100]

    def _set_patch_status(self, patch_id: str, status: str):
        queue = self.state.setdefault("patch_queue", [])
        for item in queue:
            if item.get("patch_id") == patch_id:
                item["status"] = status
                item["updated_at"] = self._utc_iso()
                return
        queue.append(
            {
                "patch_id": patch_id,
                "status": status,
                "created_at": self._utc_iso(),
                "updated_at": self._utc_iso(),
                "affected_files": [],
            }
        )

    def _attach_test_results(self, patch_id: str, test_results: List[Dict[str, Any]], success: bool):
        queue = self.state.setdefault("patch_queue", [])
        for item in queue:
            if item.get("patch_id") == patch_id:
                item["test_results"] = test_results
                item["tests_success"] = bool(success)
                item["updated_at"] = self._utc_iso()
                return

    def _clear_pending_for_patch(self, *, chat_id: Optional[int], patch_id: str):
        pending = self.state.setdefault("pending_apply_confirmations", {})
        if chat_id is not None:
            entry = pending.get(str(chat_id))
            if entry and entry.get("patch_id") == patch_id:
                pending.pop(str(chat_id), None)
                return
        # Fallback cleanup across chats.
        to_remove = [key for key, value in pending.items() if value.get("patch_id") == patch_id]
        for key in to_remove:
            pending.pop(key, None)

    def _new_patch_id(self) -> str:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        suffix = secrets.token_hex(3)
        return f"devpatch-{timestamp}-{suffix}"

    @staticmethod
    def _utc_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    def _help_text(self, prefix: Optional[str] = None) -> str:
        parts: List[str] = []
        if prefix:
            parts.append(prefix)
        parts.append("GenesisDevAgent commands:")
        parts.append("- /dev status")
        parts.append("- /dev plan <task>")
        parts.append("- /dev patch <task>  (writes unified diff to core/.patches/ and runs core tests)")
        parts.append("- /dev diff <patch_id>  (safe preview: file list + hunk/stat summary, no full patch body)")
        parts.append("- /dev test  (run whitelisted core tests on demand)")
        parts.append("- /dev apply <patch_id>  (outside-core changes require final `APPLY <patch_id>`)")
        parts.append("- /dev submit <patch_id>  (alias of /dev apply)")
        parts.append("- /dev abort <patch_id>")
        parts.append("Approval model: Telegram round-trip confirmations are currently implemented for patch APPLY/ABORT only.")
        return "\n".join(parts)
