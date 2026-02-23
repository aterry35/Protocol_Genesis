import unittest

from core.action_registry import ActionRisk, UnknownActionError, ValidationError
from core.policy_engine import PolicyEngine


class PolicyEngineTests(unittest.TestCase):
    def setUp(self):
        self.engine = PolicyEngine()

    def test_green_allowed_without_approval(self):
        decision = self.engine.evaluate("draft_message", {"content": "hi"}, {})
        self.assertTrue(decision.allowed)
        self.assertFalse(decision.requires_approval)
        self.assertEqual(decision.risk, ActionRisk.GREEN)

    def test_yellow_requires_approval_but_allowed(self):
        decision = self.engine.evaluate("ledger_query", {"user_id": "u1"}, {})
        self.assertTrue(decision.allowed)
        self.assertTrue(decision.requires_approval)
        self.assertEqual(decision.risk, ActionRisk.YELLOW)

    def test_red_requires_explicit_confirmation(self):
        denied = self.engine.evaluate("send_file", {"path": "/tmp/demo.txt"}, {})
        self.assertFalse(denied.allowed)
        self.assertTrue(denied.requires_approval)
        allowed = self.engine.evaluate(
            "send_file",
            {"path": "/tmp/demo.txt"},
            {"explicit_user_confirmation": True},
        )
        self.assertTrue(allowed.allowed)
        self.assertFalse(allowed.requires_approval)

    def test_panic_state_rules(self):
        green = self.engine.evaluate("draft_message", {"content": "hi"}, {"panic_state": True})
        yellow = self.engine.evaluate("ledger_query", {"user_id": "u1"}, {"panic_state": True})
        red = self.engine.evaluate(
            "send_message",
            {"channel": "telegram", "content": "hi"},
            {"panic_state": True, "explicit_user_confirmation": True},
        )
        self.assertTrue(green.allowed)
        self.assertFalse(green.requires_approval)
        self.assertTrue(yellow.allowed)
        self.assertTrue(yellow.requires_approval)
        self.assertFalse(red.allowed)

    def test_unknown_action_propagates_action_registry_error(self):
        with self.assertRaises(UnknownActionError):
            self.engine.evaluate("not_real", {}, {})

    def test_invalid_payload_propagates_action_registry_validation_error(self):
        with self.assertRaises(ValidationError):
            self.engine.evaluate("send_message", {"content": "missing channel"}, {})


if __name__ == "__main__":
    unittest.main()
