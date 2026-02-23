import os
import sys
import tempfile
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.dev_agent.patching import PatchError, PatchManager


class PatchManagerTests(unittest.TestCase):
    def test_rejects_path_outside_repo(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            os.makedirs(os.path.join(tmp_dir, "core", ".patches"), exist_ok=True)
            manager = PatchManager(repo_root=tmp_dir)
            patch_text = (
                "diff --git a/../evil.txt b/../evil.txt\n"
                "--- a/../evil.txt\n"
                "+++ b/../evil.txt\n"
                "@@ -0,0 +1,1 @@\n"
                "+nope\n"
            )
            with self.assertRaises(PatchError):
                manager.write_patch("bad", patch_text)

    def test_python_applier_can_add_file_under_core(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            core_dir = os.path.join(tmp_dir, "core")
            os.makedirs(core_dir, exist_ok=True)
            manager = PatchManager(repo_root=tmp_dir)
            patch_id = "addfile"
            patch_text = (
                "diff --git a/core/hello.txt b/core/hello.txt\n"
                "new file mode 100644\n"
                "index 0000000..1111111\n"
                "--- /dev/null\n"
                "+++ b/core/hello.txt\n"
                "@@ -0,0 +1,2 @@\n"
                "+hello\n"
                "+world\n"
            )
            manager.write_patch(patch_id, patch_text)

            original_is_git_repo = manager._is_git_repo
            manager._is_git_repo = lambda: False  # Force python fallback for test.
            try:
                result = manager.apply_patch(patch_id)
            finally:
                manager._is_git_repo = original_is_git_repo

            self.assertTrue(result.success)
            with open(os.path.join(tmp_dir, "core", "hello.txt"), "r", encoding="utf-8") as file_obj:
                self.assertEqual(file_obj.read(), "hello\nworld\n")

    def test_does_not_false_positive_on_text_containing_binary_files_phrase(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            os.makedirs(os.path.join(tmp_dir, "core"), exist_ok=True)
            manager = PatchManager(repo_root=tmp_dir)
            patch_text = (
                "diff --git a/core/readme.txt b/core/readme.txt\n"
                "new file mode 100644\n"
                "index 0000000..1111111\n"
                "--- /dev/null\n"
                "+++ b/core/readme.txt\n"
                "@@ -0,0 +1,2 @@\n"
                "+Binary files are not allowed in patch metadata, but this is just text.\n"
                "+Still a normal text file.\n"
            )
            inspection = manager.inspect_patch_text(patch_text)
            self.assertTrue(inspection.is_valid)
            self.assertFalse(inspection.has_binary_diff)
            self.assertIn("core/readme.txt", inspection.affected_files)


if __name__ == "__main__":
    unittest.main()
