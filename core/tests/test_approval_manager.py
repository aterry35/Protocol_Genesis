import time
import unittest

from core.approval_manager import ApprovalManager


class ApprovalManagerTests(unittest.TestCase):
    def test_token_expires(self):
        manager = ApprovalManager()
        req = manager.create_request("send_message", {"content": "hi"}, ttl_seconds=1)
        time.sleep(1.1)
        self.assertFalse(manager.verify(req.approval_id, "send_message", {"content": "hi"}))

    def test_payload_mismatch_rejected(self):
        manager = ApprovalManager()
        req = manager.create_request("send_message", {"content": "hi"})
        self.assertTrue(manager.grant(req.approval_id))
        self.assertFalse(manager.verify(req.approval_id, "send_message", {"content": "bye"}))

    def test_correct_grant_accepted(self):
        manager = ApprovalManager()
        payload = {"content": "hello"}
        req = manager.create_request("send_message", payload, correlation_id="c1")
        self.assertTrue(manager.grant(req.approval_id))
        self.assertTrue(manager.verify(req.approval_id, "send_message", payload))

    def test_deny_rejects(self):
        manager = ApprovalManager()
        payload = {"content": "hello"}
        req = manager.create_request("send_message", payload)
        self.assertTrue(manager.deny(req.approval_id))
        self.assertFalse(manager.verify(req.approval_id, "send_message", payload))


if __name__ == "__main__":
    unittest.main()
