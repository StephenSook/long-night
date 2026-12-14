"""tests/guest/coverage.py writes the same notes and limits that docs/coverage.json holds.

The register is generated. If its notes are corrected by hand only, the next
run puts the old text back.
"""
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class CoverageNotesTest(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("coverage_harness", ROOT / "tests/guest/coverage.py")
        self.harness = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.harness)
        self.rows = json.loads((ROOT / "docs/coverage.json").read_text())["wrappers"]

    def test_the_generator_and_the_register_agree_on_every_uncovered_row(self):
        register = [(r["wrapper"], r["note"]) for r in self.rows if r["status"] == "UNCOVERED"]
        self.assertEqual(self.harness.UNCOVERED, register)

    def test_the_generator_and_the_register_agree_on_every_limit(self):
        register = {r["wrapper"]: r["limit"] for r in self.rows if "limit" in r}
        self.assertEqual(self.harness.LIMITS, register)
        self.assertIn("voids the run", register["timer_getoverrun"])


if __name__ == "__main__":
    unittest.main()
