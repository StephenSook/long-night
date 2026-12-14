"""tests/guest/coverage.py writes the same notes for the uncovered rows that docs/coverage.json holds.

The register is generated. If its notes are corrected by hand only, the next
run puts the old text back.
"""
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class CoverageNotesTest(unittest.TestCase):
    def test_the_generator_and_the_register_agree_on_every_uncovered_row(self):
        spec = importlib.util.spec_from_file_location("coverage_harness", ROOT / "tests/guest/coverage.py")
        harness = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(harness)
        rows = json.loads((ROOT / "docs/coverage.json").read_text())["wrappers"]
        register = [(r["wrapper"], r["note"]) for r in rows if r["status"] == "UNCOVERED"]
        self.assertEqual(harness.UNCOVERED, register)


if __name__ == "__main__":
    unittest.main()
