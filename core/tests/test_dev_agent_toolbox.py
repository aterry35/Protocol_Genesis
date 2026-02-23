import os
import sys
import tempfile
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.dev_agent.toolbox import DevAgentToolbox


class DevAgentToolboxTests(unittest.TestCase):
    def test_write_core_file_blocks_outside_core(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            os.makedirs(os.path.join(tmp_dir, "core"), exist_ok=True)
            toolbox = DevAgentToolbox(repo_root=tmp_dir)
            with self.assertRaises(PermissionError):
                toolbox.write_core_file("src/main.py", "print('no')")

    def test_read_file_blocks_escape(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            os.makedirs(os.path.join(tmp_dir, "core"), exist_ok=True)
            toolbox = DevAgentToolbox(repo_root=tmp_dir)
            with self.assertRaises(PermissionError):
                toolbox.read_file("../outside.txt")

    def test_whitelist_rejects_arbitrary_shell_like_command(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            os.makedirs(os.path.join(tmp_dir, "core"), exist_ok=True)
            toolbox = DevAgentToolbox(repo_root=tmp_dir)
            with self.assertRaises(PermissionError):
                toolbox._assert_command_allowed(["python", "-c", "print(1)"])

    def test_summarize_patch_file_returns_safe_stats(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            os.makedirs(os.path.join(tmp_dir, "core", ".patches"), exist_ok=True)
            toolbox = DevAgentToolbox(repo_root=tmp_dir)
            patch_id = "preview1"
            patch_text = (
                "diff --git a/core/demo.txt b/core/demo.txt\n"
                "new file mode 100644\n"
                "index 0000000..1111111\n"
                "--- /dev/null\n"
                "+++ b/core/demo.txt\n"
                "@@ -0,0 +1,2 @@\n"
                "+hello\n"
                "+world\n"
            )
            toolbox.write_patch_file(patch_id, patch_text)
            summary = toolbox.summarize_patch_file(patch_id)
            self.assertTrue(summary["is_valid"])
            self.assertEqual(summary["additions"], 2)
            self.assertEqual(summary["removals"], 0)
            self.assertIn("core/demo.txt", summary["affected_files"])
            self.assertTrue(summary["hunk_headers"])


if __name__ == "__main__":
    unittest.main()
