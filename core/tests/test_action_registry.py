import unittest

from core.action_registry import ActionRegistry, ActionRisk, DraftPlanInput, UnknownActionError, ValidationError


class ActionRegistryTests(unittest.TestCase):
    def test_unknown_action_rejected(self):
        registry = ActionRegistry()
        with self.assertRaises(UnknownActionError):
            registry.validate("does_not_exist", {})

    def test_valid_payload_returns_typed_instance(self):
        registry = ActionRegistry()
        payload = {"title": "Phase 2", "steps": ["Implement", "Test", "Report"]}
        result = registry.validate("draft_plan", payload)
        self.assertIsInstance(result, DraftPlanInput)
        self.assertEqual(result.title, "Phase 2")
        self.assertEqual(result.steps[0], "Implement")

    def test_missing_field_rejected(self):
        registry = ActionRegistry()
        with self.assertRaises(ValidationError) as ctx:
            registry.validate("send_message", {"content": "hello"})
        self.assertIn("missing required field `channel`", str(ctx.exception))

    def test_wrong_type_rejected(self):
        registry = ActionRegistry()
        with self.assertRaises(ValidationError) as ctx:
            registry.validate("draft_plan", {"title": "x", "steps": "not-a-list"})
        self.assertIn("steps", str(ctx.exception))

        with self.assertRaises(ValidationError) as ctx2:
            registry.validate("draft_plan", {"title": "x", "steps": ["ok", 123]})
        self.assertIn("steps[1]", str(ctx2.exception))

    def test_risk_tiers_are_correct(self):
        registry = ActionRegistry()
        self.assertEqual(registry.get("draft_message").risk, ActionRisk.GREEN)
        self.assertEqual(registry.get("ledger_query").risk, ActionRisk.YELLOW)
        self.assertEqual(registry.get("send_file").risk, ActionRisk.RED)
        self.assertEqual(registry.get("post_social").risk, ActionRisk.RED)


if __name__ == "__main__":
    unittest.main()
