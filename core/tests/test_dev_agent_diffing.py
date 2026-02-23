import os
import sys
import tempfile
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.dev_agent.diffing import generate_unified_diff_between_trees


class DevAgentDiffingTests(unittest.TestCase):
    def test_generates_unified_diff_for_text_change(self):
        with tempfile.TemporaryDirectory() as src_root, tempfile.TemporaryDirectory() as staging_root:
            os.makedirs(os.path.join(src_root, "core", "module"), exist_ok=True)
            os.makedirs(os.path.join(staging_root, "core", "module"), exist_ok=True)
            src_file = os.path.join(src_root, "core", "module", "demo.py")
            dst_file = os.path.join(staging_root, "core", "module", "demo.py")
            with open(src_file, "w", encoding="utf-8") as file_obj:
                file_obj.write("value = 1\n")
            with open(dst_file, "w", encoding="utf-8") as file_obj:
                file_obj.write("value = 2\n")

            diff_text = generate_unified_diff_between_trees(
                source_root=src_root,
                staging_root=staging_root,
                include_roots=("core",),
            )
            self.assertIn("--- a/core/module/demo.py", diff_text)
            self.assertIn("+++ b/core/module/demo.py", diff_text)
            self.assertIn("@@ ", diff_text)
            self.assertIn("-value = 1", diff_text)
            self.assertIn("+value = 2", diff_text)

    def test_skips_binary_files(self):
        with tempfile.TemporaryDirectory() as src_root, tempfile.TemporaryDirectory() as staging_root:
            os.makedirs(os.path.join(src_root, "core"), exist_ok=True)
            os.makedirs(os.path.join(staging_root, "core"), exist_ok=True)
            src_file = os.path.join(src_root, "core", "blob.bin")
            dst_file = os.path.join(staging_root, "core", "blob.bin")
            with open(src_file, "wb") as file_obj:
                file_obj.write(b"\x00\x01\x02\x03")
            with open(dst_file, "wb") as file_obj:
                file_obj.write(b"\x00\x01\x02\x04")

            diff_text = generate_unified_diff_between_trees(
                source_root=src_root,
                staging_root=staging_root,
                include_roots=("core",),
            )
            self.assertEqual(diff_text, "")

    def test_no_changes_returns_empty_diff(self):
        with tempfile.TemporaryDirectory() as src_root, tempfile.TemporaryDirectory() as staging_root:
            os.makedirs(os.path.join(src_root, "core"), exist_ok=True)
            os.makedirs(os.path.join(staging_root, "core"), exist_ok=True)
            src_file = os.path.join(src_root, "core", "same.txt")
            dst_file = os.path.join(staging_root, "core", "same.txt")
            for path in (src_file, dst_file):
                with open(path, "w", encoding="utf-8") as file_obj:
                    file_obj.write("same\n")

            diff_text = generate_unified_diff_between_trees(
                source_root=src_root,
                staging_root=staging_root,
                include_roots=("core",),
            )
            self.assertEqual(diff_text, "")

    def test_new_file_with_blank_lines_has_no_unprefixed_blank_hunk_lines(self):
        with tempfile.TemporaryDirectory() as src_root, tempfile.TemporaryDirectory() as staging_root:
            os.makedirs(os.path.join(src_root, "core", "dev_agent"), exist_ok=True)
            os.makedirs(os.path.join(staging_root, "core", "dev_agent"), exist_ok=True)

            dst_file = os.path.join(staging_root, "core", "dev_agent", "README.md")
            with open(dst_file, "w", encoding="utf-8") as file_obj:
                file_obj.write(
                    "# Dev Agent Workflow\n\n"
                    "1. Plan\n\n"
                    "2. Patch\n\n"
                    "3. Test\n"
                )

            diff_text = generate_unified_diff_between_trees(
                source_root=src_root,
                staging_root=staging_root,
                include_roots=("core",),
            )

            self.assertIn("core/dev_agent/README.md", diff_text)
            self.assertIn("@@ ", diff_text)
            self.assertIn("+\n", diff_text)  # blank added line is represented as '+' line

            in_hunk = False
            for line in diff_text.splitlines(keepends=True):
                if line.startswith("@@ "):
                    in_hunk = True
                    continue
                if line.startswith("diff --git ") or line.startswith("--- ") or line.startswith("+++ "):
                    in_hunk = False
                    continue
                if not in_hunk:
                    continue
                self.assertNotEqual(
                    line,
                    "\n",
                    "Raw blank lines inside a hunk corrupt patches; blank additions must be '+' lines.",
                )


if __name__ == "__main__":
    unittest.main()
