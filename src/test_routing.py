import json
import unittest

from command_models import CommandValidationError, CoordinatorCommand
from main import AgentSystem


class TestRouting(unittest.TestCase):
    def setUp(self):
        # Avoid full runtime boot for unit tests.
        self.system = AgentSystem.__new__(AgentSystem)

    def test_normal_routing(self):
        cmd = CoordinatorCommand(delegate_to="sysadmin", args="list files")
        agent, _ = self.system._resolve_target_agent(cmd)
        self.assertEqual(agent, "sysadmin")

    def test_shadow_routing_no_file(self):
        cmd = CoordinatorCommand(delegate_to="shadow", args="I am sad")
        agent, _ = self.system._resolve_target_agent(cmd)
        self.assertEqual(agent, "shadow")

    def test_shadow_routing_with_file_keyword(self):
        cmd = CoordinatorCommand(
            delegate_to="shadow", args="find preview_1.mp4 and send it to me"
        )
        agent, _ = self.system._resolve_target_agent(cmd)
        self.assertEqual(agent, "sysadmin")

    def test_parse_coordinator_command_from_markdown(self):
        raw = '```json\n{"delegate_to":"The Shadow","args":"hello"}\n```'
        command = self.system._parse_coordinator_command(raw)
        self.assertEqual(command.delegate_to, "shadow")
        self.assertEqual(command.args, "hello")

    def test_parse_coordinator_command_rejects_invalid_delegate(self):
        raw = json.dumps({"delegate_to": "invalid", "args": "hello"})
        with self.assertRaises(CommandValidationError):
            self.system._parse_coordinator_command(raw)

    def test_parse_sysadmin_command_accepts_find_file(self):
        raw = json.dumps({"action": "find_file", "filename": "report.pdf"})
        cmd = self.system._parse_sysadmin_command(raw)
        self.assertIsNotNone(cmd)
        self.assertEqual(cmd.filename, "report.pdf")

    def test_parse_sysadmin_command_rejects_path(self):
        raw = json.dumps({"action": "find_file", "filename": "../secret.txt"})
        cmd = self.system._parse_sysadmin_command(raw)
        self.assertIsNone(cmd)


if __name__ == "__main__":
    unittest.main()
