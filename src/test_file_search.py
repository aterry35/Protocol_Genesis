import os
import tempfile
import unittest

from file_tools import FileTools


class TestFileTools(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.allowed_root = self.temp_dir.name

        docs_dir = os.path.join(self.allowed_root, "docs")
        os.makedirs(docs_dir, exist_ok=True)
        with open(os.path.join(docs_dir, "report.txt"), "w", encoding="utf-8") as f:
            f.write("hello")

        denied_dir = os.path.join(self.allowed_root, ".ssh")
        os.makedirs(denied_dir, exist_ok=True)
        with open(os.path.join(denied_dir, "report.txt"), "w", encoding="utf-8") as f:
            f.write("secret")

        self.file_tools = FileTools(allowed_roots=[self.allowed_root], max_results=3)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_find_file_returns_allowed_match(self):
        matches = self.file_tools.find_file("report.txt")
        self.assertTrue(matches)
        self.assertTrue(any(path.endswith("docs/report.txt") for path in matches))

    def test_denied_directory_paths_are_blocked(self):
        denied_path = os.path.join(self.allowed_root, ".ssh", "report.txt")
        self.assertFalse(self.file_tools.is_path_allowed(denied_path))

    def test_outside_allowed_root_is_blocked(self):
        outside = "/tmp/report.txt"
        self.assertFalse(self.file_tools.is_path_allowed(outside))


if __name__ == "__main__":
    unittest.main()
