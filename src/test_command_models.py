import unittest

from command_models import (
    CommandValidationError,
    CoordinatorCommand,
    SysadminFindFileCommand,
    extract_json_payload,
)


class TestCommandModels(unittest.TestCase):
    def test_extract_json_payload_from_fenced_block(self):
        raw = '```json\n{"delegate_to":"sysadmin","args":"find file"}\n```'
        payload = extract_json_payload(raw)
        self.assertEqual(payload["delegate_to"], "sysadmin")

    def test_coordinator_command_validation(self):
        payload = {"delegate_to": "shadow", "args": "remember this"}
        command = CoordinatorCommand.from_payload(payload)
        self.assertEqual(command.delegate_to, "shadow")
        self.assertEqual(command.args, "remember this")

    def test_coordinator_command_rejects_bad_agent(self):
        payload = {"delegate_to": "not_real", "args": "hello"}
        with self.assertRaises(CommandValidationError):
            CoordinatorCommand.from_payload(payload)

    def test_sysadmin_command_rejects_path(self):
        payload = {"action": "find_file", "filename": "nested/report.txt"}
        with self.assertRaises(CommandValidationError):
            SysadminFindFileCommand.from_payload(payload)


if __name__ == "__main__":
    unittest.main()
