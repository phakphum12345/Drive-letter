import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from tool_emulator import list_tools, to_owner_chat
class EmulatorTests(unittest.TestCase):
    def test_manifest(self):
        self.assertEqual(list_tools()["tools"][0]["name"], "schedule.generate")
    def test_transform(self):
        b = to_owner_chat({"tool": "schedule.generate", "input": {"month": "2026-07"}})
        self.assertEqual(b["requested_tools"], ["schedule.generate"])
        self.assertIn("2026-07", b["text"])
    def test_unknown(self):
        self.assertIsNone(to_owner_chat({"tool": "nope", "input": {}}))
if __name__ == "__main__":
    unittest.main()
