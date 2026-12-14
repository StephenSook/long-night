"""The headline numbers in README.md, JUDGES.md and the site pages match the
committed evidence, and a changed number fails the check."""

import contextlib
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path

from tools.numbers import HEADLINES, check_headlines, headline_values

ROOT = Path(__file__).resolve().parents[2]


def run(texts=None, pages=None):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        passed = check_headlines(ROOT, pages, texts)
    return passed, out.getvalue()


class Headlines(unittest.TestCase):
    def test_failure_days_come_from_logs_even_if_receipts_are_wrong(self):
        from unittest.mock import patch
        from tools.numbers import _runs

        def edited(root, relative):
            runs = _runs(root, relative)
            for run in runs:
                run["failure_vns"] = 42
            return runs

        with patch("tools.numbers._runs", edited):
            values = headline_values()
        self.assertEqual((values["table_day_6"], values["wrap_day_6"], values["mqtt_day"]),
                         ("170.666667", "248.551389", "49.710069"))

    def test_the_committed_files_pass(self):
        passed, out = run()
        self.assertTrue(passed, out)
        phrases = sum(len(phrases) for phrases in HEADLINES.values())
        self.assertIn(f"checked {phrases} headline phrase(s) in 6 file(s), 0 error(s)", out)

    def test_the_cli_runs_it_with_a_bare_exit_code(self):
        green = subprocess.run([sys.executable, str(ROOT / "tools/numbers.py"), "--headlines"],
                               capture_output=True, text=True)
        self.assertEqual(green.returncode, 0, green.stdout + green.stderr)

    def test_values_come_from_the_receipts_and_logs(self):
        values = headline_values()
        counted = json.loads((ROOT / "evidence/counted-3/runs.json").read_text())["runs"]
        table = {run["failure_day"] for run in counted if run["case"] == "table"}
        wrap = {run["failure_day"] for run in counted if run["case"] == "wrap"}
        self.assertEqual(table, {170.666667})
        self.assertEqual(wrap, {248.551389})
        self.assertEqual((values["table_day"], values["table_day_6"]), ("170.67", "170.666667"))
        self.assertEqual((values["wrap_day"], values["wrap_day_6"]), ("248.55", "248.551389"))
        self.assertEqual(values["counted_logs"], str(len(counted)))
        self.assertEqual(values["clean_day"], "3,652")
        rows = json.loads((ROOT / "docs/coverage.json").read_text())["wrappers"]
        self.assertEqual((values["coverage_rows"], values["coverage_covered"], values["coverage_uncovered"]),
                         (str(len(rows)), str(sum(row["status"] == "COVERED" for row in rows)),
                          str(sum(row["status"] == "UNCOVERED" for row in rows))))
        self.assertEqual((values["fkey_day"], values["fkey_horizon"]), ("25.534722", "3,652"))

    def test_a_readme_copy_with_one_changed_number_fails(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertEqual(readme.count("170.67 and"), 1)
        passed, out = run({"README.md": readme.replace("170.67 and", "170.68 and")})
        self.assertFalse(passed)
        self.assertIn("README.md: expected the evidence's numbers in: 'fail on virtual days 170.67 and 248.55.'", out)
        # The stray check names the line the drifted number is on.
        line = readme[:readme.index("170.67 and")].count("\n") + 1
        self.assertIn(f"README.md:{line}: '170.68' is not the evidence's table_day '170.67'", out)

    def test_a_changed_count_fails(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        passed, out = run({"README.md": readme.replace("has 49 rows. 33 are COVERED", "has 49 rows. 34 are COVERED")})
        self.assertFalse(passed)
        self.assertIn("'`docs/coverage.json` has 49 rows. 33 are COVERED'", out)
        judges = (ROOT / "JUDGES.md").read_text(encoding="utf-8")
        passed, out = run({"JUDGES.md": judges.replace("The 15 logs cover", "The 16 logs cover")})
        self.assertFalse(passed)
        self.assertIn("JUDGES.md: expected the evidence's numbers in: 'The 15 logs cover two planted defects'", out)

    def test_a_stray_drifted_number_anywhere_fails(self):
        page = (ROOT / "web/site/panel.html").read_text(encoding="utf-8")
        passed, out = run({"panel.html": page + "\n<p>It ran to virtual day 3,653.</p>\n"})
        self.assertFalse(passed)
        self.assertIn("'3,653' is not the evidence's clean_day '3,652'", out)
        judges = (ROOT / "JUDGES.md").read_text(encoding="utf-8")
        passed, out = run({"JUDGES.md": judges + "\nThe wrap fails on day 248.56.\n"})
        self.assertFalse(passed)
        self.assertIn("'248.56' is not the evidence's wrap_day '248.55'", out)

    def test_svg_coordinates_are_not_read_as_claims(self):
        page = (ROOT / "web/site/index.html").read_text(encoding="utf-8")
        passed, out = run({"index.html": page + '\n<svg><rect x="894" y="152.8" width="248.24"/></svg>\n'})
        self.assertTrue(passed, out)
        passed, out = run({"index.html": page + "\n<p>Day 248.24.</p>\n"})
        self.assertFalse(passed)

    def test_a_page_that_lost_its_claim_fails(self):
        page = (ROOT / "web/site/judge.html").read_text(encoding="utf-8")
        passed, out = run({"judge.html": page.replace("rebuilds all 15 counted logs", "rebuilds the counted logs")})
        self.assertFalse(passed)
        self.assertIn("judge.html: expected the evidence's numbers in: 'rebuilds all 15 counted logs'", out)


if __name__ == "__main__":
    unittest.main()
