import os
import sys
import tempfile
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.dev_agent.service import DevAgentService


def _make_service(repo_root: str, llm_generate=None):
    os.makedirs(os.path.join(repo_root, "core"), exist_ok=True)
    os.makedirs(os.path.join(repo_root, "roles"), exist_ok=True)
    os.makedirs(os.path.join(repo_root, "src"), exist_ok=True)
    return DevAgentService(repo_root=repo_root, llm_generate=llm_generate, role_loader=None)


class DevAgentServiceNormalizationTests(unittest.TestCase):
    def test_accepts_edits_schema(self):
        with tempfile.TemporaryDirectory() as repo_root:
            service = _make_service(repo_root)
            ops = service.normalize_edit_plan(
                '{"edits":[{"path":"core/dev_agent/README.md","op":"write","content":"# hi\\n"}]}'
            )
            self.assertEqual(len(ops), 1)
            self.assertEqual(ops[0].type, "write")
            self.assertEqual(ops[0].path, "core/dev_agent/README.md")

    def test_accepts_operations_schema(self):
        with tempfile.TemporaryDirectory() as repo_root:
            service = _make_service(repo_root)
            ops = service.normalize_edit_plan(
                '{"operations":[{"type":"write_file","path":"core/event_ledger/ledger.py","content":"x=1\\n"}]}'
            )
            self.assertEqual(len(ops), 1)
            self.assertEqual(ops[0].type, "write")
            self.assertEqual(ops[0].path, "core/event_ledger/ledger.py")

    def test_accepts_files_map_schema(self):
        with tempfile.TemporaryDirectory() as repo_root:
            service = _make_service(repo_root)
            raw = (
                "Some prose before JSON.\n"
                '{"files":{"core/dev_agent/README.md":"# Dev Agent\\n","core/watchers/README.md":"# Watchers\\n"}}'
                "\nMore prose after."
            )
            ops = service.normalize_edit_plan(raw)
            self.assertEqual(len(ops), 2)
            self.assertTrue(all(op.type == "write" for op in ops))

    def test_op_aliases(self):
        with tempfile.TemporaryDirectory() as repo_root:
            service = _make_service(repo_root)
            ops = service.normalize_edit_plan(
                '{"edits":['
                '{"path":"core/dev_agent/a.txt","op":"create","content":"a"},'
                '{"path":"core/dev_agent/b.txt","op":"upsert","content":"b"},'
                '{"path":"core/dev_agent/c.txt","op":"put","content":"c"},'
                '{"path":"core/dev_agent/d.txt","op":"remove"}'
                ']}'
            )
            self.assertEqual([op.type for op in ops], ["write", "write", "write", "delete"])

    def test_rejects_absolute_or_parent_paths(self):
        with tempfile.TemporaryDirectory() as repo_root:
            service = _make_service(repo_root)
            with self.assertRaises(ValueError):
                service.normalize_edit_plan(
                    '{"files":{"/etc/passwd":"x"}}'
                )
            with self.assertRaises(ValueError):
                service.normalize_edit_plan(
                    '{"files":{"../escape.txt":"x"}}'
                )

    def test_derive_targets_from_task_with_explicit_path(self):
        with tempfile.TemporaryDirectory() as repo_root:
            service = _make_service(repo_root)
            targets = service.derive_target_paths_from_task(
                "Add core/dev_agent/README.md with workflow notes"
            )
            self.assertEqual(targets, ["core/dev_agent/README.md"])

    def test_derived_targets_excludes_db(self):
        with tempfile.TemporaryDirectory() as repo_root:
            service = _make_service(repo_root)
            targets = service.derive_target_paths_from_task(
                "Implement event ledger using core/events.db and update core/event_ledger/ plus core/.state/workspaces/tmp.txt"
            )
            self.assertIn("core/event_ledger", targets)
            self.assertNotIn("core/events.db", targets)
            self.assertFalse(any(path.endswith(".db") for path in targets))
            self.assertFalse(any(path.startswith("core/.state") for path in targets))

    def test_derive_targets_from_keywords(self):
        with tempfile.TemporaryDirectory() as repo_root:
            service = _make_service(repo_root)
            targets = service.derive_target_paths_from_task(
                "Implement event ledger and policy scaffolding"
            )
            self.assertIn("core/event_ledger/", targets)
            self.assertIn("core/policy_engine/", targets)

    def test_retries_once_on_unrecognized_schema_with_derived_targets(self):
        with tempfile.TemporaryDirectory() as repo_root:
            prompts = []

            def fake_llm(_role_prompt: str, user_prompt: str) -> str:
                prompts.append(user_prompt)
                # first structured attempt returns unknown schema
                if len(prompts) == 1:
                    return '{"unknown":[{"x":1}]}'
                # retry returns valid schema wrapped with prose
                return (
                    "Retrying with valid schema.\n"
                    '{"operations":[{"type":"write_file","path":"core/dev_agent/README.md","content":"# ok\\n"}]}'
                )

            service = _make_service(repo_root, llm_generate=fake_llm)
            ops, diag = service._generate_structured_edit_ops_with_retry(
                task="Add core/dev_agent/README.md",
                patch_id="p1",
                plan_text="1. Add README",
                target_paths=["core/dev_agent/README.md"],
            )
            self.assertEqual(len(ops), 1)
            self.assertTrue(diag.get("retry_used"))
            self.assertEqual(diag.get("schema_detected"), "operations")
            self.assertEqual(len(prompts), 2)
            self.assertIn("Target paths:", prompts[1])
            self.assertIn("core/dev_agent/README.md", prompts[1])

    def test_fallback_generates_ops_from_targets(self):
        with tempfile.TemporaryDirectory() as repo_root:
            service = _make_service(repo_root)
            ops, ensured_dirs, notes, mode = service._build_fallback_ops_from_targets(
                task="Add core/dev_agent/README.md and scaffold core/watchers/",
                derived_targets=[
                    "core/dev_agent/README.md",
                    "core/watchers/",
                    "core/events.db",
                ],
            )
            self.assertEqual(mode, "deterministic-target-fallback")
            self.assertEqual([op.path for op in ops], ["core/dev_agent/README.md"])
            self.assertTrue(any("Built deterministic fallback" in note for note in notes))
            self.assertIn("core/watchers/", ensured_dirs)
            self.assertNotIn("core/events.db", [op.path for op in ops])

    def test_event_ledger_template_fallback_produces_files(self):
        with tempfile.TemporaryDirectory() as repo_root:
            service = _make_service(repo_root)
            ops, ensured_dirs, _notes, mode = service._build_fallback_ops_from_targets(
                task="Implement event ledger backbone with sqlite schema",
                derived_targets=["core/event_ledger/"],
            )
            self.assertEqual(mode, "deterministic-event-ledger-template")
            paths = [op.path for op in ops]
            self.assertEqual(
                sorted(paths),
                sorted(
                    [
                        "core/event_ledger/__init__.py",
                        "core/event_ledger/event.py",
                        "core/event_ledger/ledger.py",
                        "core/event_ledger/sqlite_ledger.py",
                        "core/tests/test_event_ledger.py",
                    ]
                ),
            )
            self.assertIn("core/event_ledger/", ensured_dirs)
            self.assertIn("core/tests/", ensured_dirs)

    def test_action_registry_template_fallback_produces_files(self):
        with tempfile.TemporaryDirectory() as repo_root:
            service = _make_service(repo_root)
            ops, ensured_dirs, _notes, mode = service._build_fallback_ops_from_targets(
                task="Phase 2.2 Action Registry implementation under core/action_registry",
                derived_targets=["core/action_registry/"],
            )
            self.assertEqual(mode, "deterministic-action-registry-template")
            paths = [op.path for op in ops]
            self.assertEqual(
                sorted(paths),
                sorted(
                    [
                        "core/action_registry/__init__.py",
                        "core/action_registry/action_types.py",
                        "core/action_registry/schemas.py",
                        "core/action_registry/registry.py",
                        "core/tests/test_action_registry.py",
                    ]
                ),
            )
            self.assertIn("core/action_registry/", ensured_dirs)
            self.assertIn("core/tests/", ensured_dirs)

    def test_approval_manager_template_fallback_produces_files(self):
        with tempfile.TemporaryDirectory() as repo_root:
            service = _make_service(repo_root)
            ops, ensured_dirs, _notes, mode = service._build_fallback_ops_from_targets(
                task="Phase 2.4 (DETERMINISTIC): Implement core/approval_manager v1",
                derived_targets=["core/approval_manager/", "core/tests/test_approval_manager.py"],
            )
            self.assertEqual(mode, "deterministic-approval-manager-template")
            paths = [op.path for op in ops]
            self.assertEqual(
                sorted(paths),
                sorted(
                    [
                        "core/approval_manager/__init__.py",
                        "core/approval_manager/manager.py",
                        "core/tests/test_approval_manager.py",
                    ]
                ),
            )
            self.assertIn("core/approval_manager/", ensured_dirs)
            self.assertIn("core/tests/", ensured_dirs)

    def test_strict_deterministic_task_without_template_fails_safe(self):
        with tempfile.TemporaryDirectory() as repo_root:
            service = _make_service(repo_root)
            with self.assertRaises(ValueError) as ctx:
                service._build_fallback_ops_from_targets(
                    task="Phase 2.9 (DETERMINISTIC): implement core/watchers v2",
                    derived_targets=["core/watchers/", "core/tests/test_watchers.py"],
                )
            self.assertIn("no deterministic template pack matches", str(ctx.exception).lower())

    def test_generic_fallback_python_is_syntax_valid_with_multiline_task(self):
        with tempfile.TemporaryDirectory() as repo_root:
            service = _make_service(repo_root)
            raw = service._deterministic_fallback_file_content(
                task=(
                    "Phase X (DETERMINISTIC): test fallback\\n"
                    "Write these files:\\n"
                    "- core/tests/test_policy_engine.py\\n"
                    "Return patch proposal."
                ),
                rel_path="core/tests/test_policy_engine.py",
            )
            compile(raw, "core/tests/test_policy_engine.py", "exec")
            self.assertIn("unittest", raw)
            self.assertIn("@unittest.skip", raw)


if __name__ == "__main__":
    unittest.main()
