import sys
import unittest
from main import AgentSystem

# Mocks to avoid real initialization
class MockGoogle:
    def __init__(self): pass
class MockLLM:
    def __init__(self, **kwargs): pass
class MockFileTools:
    def __init__(self): pass

# Monkey patch to avoid side effects during init
import main
main.GoogleClient = MockGoogle
main.LLMClient = MockLLM
main.FileTools = MockFileTools

class TestRouting(unittest.TestCase):
    def setUp(self):
        self.system = AgentSystem("dummy", "dummy", "dummy")

    def test_normal_routing(self):
        cmd = {"delegate_to": "sysadmin", "args": "list files"}
        agent, args = self.system._resolve_target_agent(cmd)
        self.assertEqual(agent, "sysadmin")

    def test_shadow_routing_no_file(self):
        cmd = {"delegate_to": "shadow", "args": "I am sad"}
        agent, args = self.system._resolve_target_agent(cmd)
        self.assertEqual(agent, "shadow")

    def test_shadow_routing_with_file_keyword(self):
        # The critical test case
        cmd = {"delegate_to": "shadow", "args": "find preview_1.mp4 and send it to me"}
        agent, args = self.system._resolve_target_agent(cmd)
        self.assertEqual(agent, "sysadmin")
        print(f"\nSUCCESS: Re-routed 'shadow' + 'find' -> '{agent}'")

    def test_shadow_routing_with_search(self):
        cmd = {"delegate_to": "shadow", "args": "search for report.pdf"}
        agent, args = self.system._resolve_target_agent(cmd)
        self.assertEqual(agent, "sysadmin")
        
    def test_normalization(self):
        cmd = {"delegate_to": "The Shadow", "args": "hello"}
        agent, args = self.system._resolve_target_agent(cmd)
        self.assertEqual(agent, "shadow")

if __name__ == '__main__':
    unittest.main()
