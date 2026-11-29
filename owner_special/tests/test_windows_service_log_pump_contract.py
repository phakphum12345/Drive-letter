from pathlib import Path
import re
import unittest


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
SERVICE_HOST_SOURCE = REPOSITORY_ROOT / "owner_special" / "windows_service" / "Program.cs"


class OwnerServiceLogPumpContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = SERVICE_HOST_SOURCE.read_text(encoding="utf-8")
        match = re.search(
            r"private static async Task PumpAsync\(.*?\n    }",
            cls.source,
            re.DOTALL,
        )
        if match is None:
            raise AssertionError("Owner Friend PumpAsync implementation was not found")
        cls.pump = match.group(0)

    def test_child_output_read_remains_async(self):
        self.assertIn("reader.ReadLineAsync(token)", self.pump)

    def test_log_file_writes_are_synchronous(self):
        self.assertIn("writer.WriteLine(", self.pump)
        self.assertNotIn("WriteLineAsync", self.pump)
        self.assertNotIn("WriteAsync", self.pump)

    def test_log_file_has_one_disposal_owner(self):
        self.assertIn("using var writer = new StreamWriter(", self.pump)
        self.assertNotIn("await using", self.pump)
        self.assertNotIn("using var stream =", self.pump)


if __name__ == "__main__":
    unittest.main()
