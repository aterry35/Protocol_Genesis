import os
import subprocess
import unittest
from unittest import mock

from codex_cli_backend import (
    build_codex_exec_command,
    extract_codex_output_text,
    run_codex_exec,
)


class CodexCLIBackendTests(unittest.TestCase):
    def test_build_command_uses_defaults(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            command = build_codex_exec_command("hello", model="gpt-5")
        self.assertEqual(command[:5], ["codex", "exec", "--quiet", "-m", "gpt-5"])
        self.assertEqual(command[-1], "hello")

    def test_build_command_respects_env_overrides(self):
        with mock.patch.dict(
            os.environ,
            {
                "CODEX_CLI_BIN": "/usr/local/bin/codex",
                "CODEX_CLI_SUBCOMMAND": "exec",
                "CODEX_CLI_QUIET": "0",
                "CODEX_CLI_EXTRA_ARGS": "--sandbox read-only --approval-mode suggest",
            },
            clear=False,
        ):
            command = build_codex_exec_command("hello")
        self.assertEqual(command[0], "/usr/local/bin/codex")
        self.assertIn("--sandbox", command)
        self.assertIn("read-only", command)
        self.assertEqual(command[-1], "hello")
        self.assertNotIn("--quiet", command)

    def test_extract_plain_text(self):
        self.assertEqual(extract_codex_output_text(" final answer \n"), "final answer")

    def test_extract_json_output_text(self):
        payload = '{"output_text":"done"}'
        self.assertEqual(extract_codex_output_text(payload), "done")

    def test_extract_json_messages(self):
        payload = '{"messages":[{"role":"assistant","content":"hello"}]}'
        self.assertEqual(extract_codex_output_text(payload), "hello")

    def test_extract_json_content_parts(self):
        payload = (
            '[{"type":"event"},{"message":{"content":"ignored"}},'
            '{"content":[{"text":"part one"},{"text":"part two"}]}]'
        )
        self.assertEqual(extract_codex_output_text(payload), "part one\npart two")

    def test_invalid_json_falls_back_to_raw(self):
        raw = '{"not": "closed"'
        self.assertEqual(extract_codex_output_text(raw), raw)

    @mock.patch("codex_cli_backend.subprocess.run")
    def test_run_retries_without_quiet_if_not_supported(self, mock_run):
        mock_run.side_effect = [
            subprocess.CompletedProcess(
                args=["codex", "exec", "--quiet"],
                returncode=2,
                stdout="",
                stderr="error: unexpected argument '--quiet' found",
            ),
            subprocess.CompletedProcess(
                args=["codex", "exec"],
                returncode=0,
                stdout="OK",
                stderr="",
            ),
        ]

        with mock.patch.dict(os.environ, {"CODEX_CLI_QUIET": "1"}, clear=False):
            result = run_codex_exec("hello", model="gpt-5")

        self.assertEqual(result, "OK")
        first_command = mock_run.call_args_list[0].args[0]
        second_command = mock_run.call_args_list[1].args[0]
        self.assertIn("--quiet", first_command)
        self.assertNotIn("--quiet", second_command)


if __name__ == "__main__":
    unittest.main()
