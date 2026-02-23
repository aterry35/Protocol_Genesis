import os
import sys
import tempfile
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.dev_agent.models import TestRunSummary
from core.dev_agent.service import DevAgentService


class DevAgentServicePatchPipelineTests(unittest.TestCase):
    def test_cmd_patch_generates_real_diff_from_structured_edits(self):
        with tempfile.TemporaryDirectory() as repo_root:
            os.makedirs(os.path.join(repo_root, "core", "dev_agent"), exist_ok=True)
            os.makedirs(os.path.join(repo_root, "roles"), exist_ok=True)
            os.makedirs(os.path.join(repo_root, "src"), exist_ok=True)

            def fake_llm_generate(role_prompt: str, user_prompt: str) -> str:
                if "Return a numbered plan only." in user_prompt:
                    return "1. Create README.\n2. Generate patch.\n3. Run tests."
                if "Accepted schemas" in user_prompt and "Target paths:" in user_prompt:
                    return (
                        "Here is the JSON plan:\n"
                        '{'
                        '"writes":['
                        '{"path":"core/dev_agent/README.md","content":"# Dev Agent\\n\\nPatch pipeline test.\\n"}'
                        '],'
                        '"deletes":[]'
                        '}'
                        "\nThanks."
                    )
                # Unified diff fallback should not be needed in this test.
                return ""

            service = DevAgentService(repo_root=repo_root, llm_generate=fake_llm_generate, role_loader=None)
            service.toolbox.run_core_tests = lambda include_pytest_if_present=True: TestRunSummary(
                success=True, command_results=[]
            )

            response = service.cmd_patch(task="add core/dev_agent/README.md", chat_id=1, user_id=2)
            self.assertIn("patch_id:", response)
            self.assertIn("changed_files:", response)
            self.assertIn("core/dev_agent/README.md", response)

            queue = service.state.get("patch_queue", [])
            self.assertTrue(queue)
            latest = queue[-1]
            patch_id = latest["patch_id"]
            self.assertEqual(latest.get("affected_files", []), ["core/dev_agent/README.md"])

            patch_file = os.path.join(repo_root, "core", ".patches", f"{patch_id}.diff")
            self.assertTrue(os.path.exists(patch_file))
            with open(patch_file, "r", encoding="utf-8") as file_obj:
                patch_text = file_obj.read()
            self.assertIn("diff --git a/core/dev_agent/README.md b/core/dev_agent/README.md", patch_text)
            self.assertIn("--- /dev/null", patch_text)
            self.assertIn("+++ b/core/dev_agent/README.md", patch_text)
            self.assertIn("@@ ", patch_text)
            self.assertNotIn("core/docs/patch_proposals/", patch_text)

    def test_patch_diff_contains_expected_files_when_json_missing(self):
        with tempfile.TemporaryDirectory() as repo_root:
            os.makedirs(os.path.join(repo_root, "core", "event_ledger"), exist_ok=True)
            os.makedirs(os.path.join(repo_root, "core", "tests"), exist_ok=True)
            os.makedirs(os.path.join(repo_root, "roles"), exist_ok=True)
            os.makedirs(os.path.join(repo_root, "src"), exist_ok=True)

            llm_calls = []

            def fake_llm_generate(role_prompt: str, user_prompt: str) -> str:
                llm_calls.append(user_prompt)
                if "Return a numbered plan only." in user_prompt:
                    return "1. Build event ledger files.\n2. Test.\n3. Report."
                if "Accepted schemas" in user_prompt and "Target paths:" in user_prompt:
                    return "I will implement this, but here is prose only with no JSON object."
                if "Generate a unified diff patch" in user_prompt:
                    return "No diff available."
                return ""

            service = DevAgentService(repo_root=repo_root, llm_generate=fake_llm_generate, role_loader=None)
            service.toolbox.run_core_tests = lambda include_pytest_if_present=True: TestRunSummary(
                success=True, command_results=[]
            )

            response = service.cmd_patch(
                task="Implement event ledger backbone under core/event_ledger with sqlite schema and tests",
                chat_id=1,
                user_id=2,
            )
            self.assertIn("patch_id:", response)
            self.assertIn("fallback_used: True", response)
            self.assertIn("core/event_ledger/sqlite_ledger.py", response)
            self.assertIn("core/tests/test_event_ledger.py", response)
            self.assertNotIn("core/events.db", response)

            latest = service.state.get("patch_queue", [])[-1]
            patch_id = latest["patch_id"]
            expected_files = [
                "core/event_ledger/__init__.py",
                "core/event_ledger/event.py",
                "core/event_ledger/ledger.py",
                "core/event_ledger/sqlite_ledger.py",
                "core/tests/test_event_ledger.py",
            ]
            self.assertEqual(sorted(latest.get("affected_files", [])), sorted(expected_files))

            patch_file = os.path.join(repo_root, "core", ".patches", f"{patch_id}.diff")
            self.assertTrue(os.path.exists(patch_file))
            with open(patch_file, "r", encoding="utf-8") as file_obj:
                patch_text = file_obj.read()
            for path in expected_files:
                self.assertIn(path, patch_text)
            self.assertNotIn("core/events.db", patch_text)
            self.assertNotIn("core/.state/", patch_text)
            self.assertEqual(llm_calls, [], "Deterministic event-ledger fallback should skip LLM calls.")

            raw_dump = os.path.join(repo_root, "core", ".state", "workspaces", patch_id, "llm_raw_response.txt")
            self.assertFalse(os.path.exists(raw_dump))

    def test_patch_diff_contains_expected_action_registry_files_when_json_missing(self):
        with tempfile.TemporaryDirectory() as repo_root:
            os.makedirs(os.path.join(repo_root, "core", "action_registry"), exist_ok=True)
            os.makedirs(os.path.join(repo_root, "core", "tests"), exist_ok=True)
            os.makedirs(os.path.join(repo_root, "roles"), exist_ok=True)
            os.makedirs(os.path.join(repo_root, "src"), exist_ok=True)

            llm_calls = []

            def fake_llm_generate(role_prompt: str, user_prompt: str) -> str:
                llm_calls.append(user_prompt)
                if "Return a numbered plan only." in user_prompt:
                    return "1. Create action registry templates.\n2. Test.\n3. Report."
                if "Accepted schemas" in user_prompt and "Target paths:" in user_prompt:
                    return "No JSON object here, only prose response."
                if "Generate a unified diff patch" in user_prompt:
                    return "No diff."
                return ""

            service = DevAgentService(repo_root=repo_root, llm_generate=fake_llm_generate, role_loader=None)
            service.toolbox.run_core_tests = lambda include_pytest_if_present=True: TestRunSummary(
                success=True, command_results=[]
            )

            response = service.cmd_patch(
                task=(
                    'Implement deterministic template pack support for "Action Registry" '
                    'inside the Dev Agent fallback generator (core/dev_agent/*), similar to '
                    "the existing deterministic-event-ledger-template. Phase 2.2"
                ),
                chat_id=1,
                user_id=2,
            )
            self.assertIn("patch_id:", response)
            self.assertIn("fallback_used: True", response)
            self.assertIn("core/action_registry/registry.py", response)
            self.assertIn("core/tests/test_action_registry.py", response)
            self.assertNotIn("core/events.db", response)

            latest = service.state.get("patch_queue", [])[-1]
            patch_id = latest["patch_id"]
            expected_files = [
                "core/action_registry/__init__.py",
                "core/action_registry/action_types.py",
                "core/action_registry/schemas.py",
                "core/action_registry/registry.py",
                "core/tests/test_action_registry.py",
            ]
            self.assertEqual(sorted(latest.get("affected_files", [])), sorted(expected_files))

            patch_file = os.path.join(repo_root, "core", ".patches", f"{patch_id}.diff")
            self.assertTrue(os.path.exists(patch_file))
            with open(patch_file, "r", encoding="utf-8") as file_obj:
                patch_text = file_obj.read()
            for path in expected_files:
                self.assertIn(path, patch_text)
            self.assertNotIn("core/.state/", patch_text)
            self.assertNotIn("core/.audit/", patch_text)
            self.assertNotIn("core/.patches/", patch_text)
            self.assertEqual(llm_calls, [], "Deterministic action-registry fallback should skip LLM calls.")

    def test_patch_diff_contains_expected_approval_manager_files_when_deterministic(self):
        with tempfile.TemporaryDirectory() as repo_root:
            os.makedirs(os.path.join(repo_root, "core", "approval_manager"), exist_ok=True)
            os.makedirs(os.path.join(repo_root, "core", "tests"), exist_ok=True)
            os.makedirs(os.path.join(repo_root, "roles"), exist_ok=True)
            os.makedirs(os.path.join(repo_root, "src"), exist_ok=True)

            llm_calls = []

            def fake_llm_generate(role_prompt: str, user_prompt: str) -> str:
                llm_calls.append(user_prompt)
                return "should not be called for deterministic approval manager"

            service = DevAgentService(repo_root=repo_root, llm_generate=fake_llm_generate, role_loader=None)
            service.toolbox.run_core_tests = lambda include_pytest_if_present=True: TestRunSummary(
                success=True, command_results=[]
            )

            response = service.cmd_patch(
                task=(
                    "Phase 2.4 (DETERMINISTIC): Implement core/approval_manager v1.\n\n"
                    "Create:\n- core/approval_manager/__init__.py\n- core/approval_manager/manager.py\n"
                    "- core/tests/test_approval_manager.py"
                ),
                chat_id=1,
                user_id=2,
            )
            self.assertIn("patch_id:", response)
            self.assertIn("deterministic-approval-manager-template", response)
            self.assertIn("core/approval_manager/manager.py", response)
            self.assertIn("core/tests/test_approval_manager.py", response)
            self.assertEqual(llm_calls, [], "Deterministic approval-manager fallback should skip LLM calls.")


if __name__ == "__main__":
    unittest.main()
