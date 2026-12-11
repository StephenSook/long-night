"""The bench's teardown marker: an aged run the bench stopped is never a result.

tests/guest/bench.py stops SLM at the end of every bench, and with it the aged
copy's last warpd run. That run's footer can say NO_FAILURE at whatever
virtual day it had reached. The bench writes teardown.txt naming each aged run
ENDED (warpd ended it on its own) or STOPPED BY BENCH, and runs.json carries
the same list, so the panel, the README and any summary can tell them apart.
"""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "guest"))

from bench import ENDED, STOPPED_BY_BENCH, classify_aged_runs, teardown_text  # noqa: E402

BENCH = ROOT / "evidence" / "bench"


class ClassifyTest(unittest.TestCase):
    def test_a_run_with_an_exit_line_ended_on_its_own(self):
        runs = ["bench-aged-1-X", "bench-aged-2-Y"]
        exits = "warpd run 1 exit 0\nventd-aged pid 7 exit 3\nwarpd run 2 stopped by bench\n"
        self.assertEqual(classify_aged_runs(runs, exits),
                         [("bench-aged-1-X", ENDED), ("bench-aged-2-Y", STOPPED_BY_BENCH)])

    def test_a_run_with_no_line_is_treated_as_stopped(self):
        # Nothing says it ended on its own, so it is not a result.
        self.assertEqual(classify_aged_runs(["bench-aged-1-X", "bench-aged-2-Y"], "warpd run 1 exit 0\n"),
                         [("bench-aged-1-X", ENDED), ("bench-aged-2-Y", STOPPED_BY_BENCH)])

    def test_a_stopped_line_wins_over_an_exit_line(self):
        exits = "warpd run 2 exit 0\nwarpd run 2 stopped by bench\n"
        self.assertEqual(classify_aged_runs(["bench-aged-2-Y"], exits), [("bench-aged-2-Y", STOPPED_BY_BENCH)])

    def test_the_run_number_comes_from_the_run_id(self):
        # Run 12 must not match an exit line for run 1 or run 2.
        exits = "warpd run 1 exit 0\nwarpd run 2 exit 0\n"
        self.assertEqual(classify_aged_runs(["bench-aged-12-Z"], exits), [("bench-aged-12-Z", STOPPED_BY_BENCH)])
        with self.assertRaises(ValueError):
            classify_aged_runs(["not-an-aged-run"], exits)

    def test_teardown_text_says_a_stopped_footer_is_not_a_result(self):
        text = teardown_text([("bench-aged-1-X", ENDED), ("bench-aged-2-Y", STOPPED_BY_BENCH)])
        lines = text.splitlines()
        self.assertTrue(lines[0].startswith("bench-aged-1-X: ENDED."))
        self.assertTrue(lines[1].startswith("bench-aged-2-Y: STOPPED BY BENCH."))
        self.assertIn("its NO_FAILURE footer is not a result", lines[1])


class CommittedBenchTest(unittest.TestCase):
    def marks(self, folder: Path) -> dict[str, str]:
        text = (folder / "teardown.txt").read_text()
        return dict(re.findall(r"^(bench-aged-\d+-\S+): (ENDED|STOPPED BY BENCH)\.", text, re.M))

    def test_every_bench_marks_each_aged_run(self):
        folders = sorted(p for p in BENCH.iterdir() if p.is_dir())
        self.assertGreater(len(folders), 0)
        for folder in folders:
            with self.subTest(folder.name):
                self.assertTrue((folder / "teardown.txt").is_file(), "no teardown.txt")
                marks = self.marks(folder)
                logs = sorted(p.stem for p in folder.glob("bench-aged-*.jsonl"))
                self.assertEqual(sorted(marks), logs)
                # Only the last aged run is stopped by the bench; every earlier one ended.
                last = max(logs, key=lambda r: int(r.split("-")[2]))
                self.assertEqual(marks[last], STOPPED_BY_BENCH)
                self.assertTrue(all(marks[r] == ENDED for r in logs if r != last), marks)

    def test_runs_json_agrees_with_the_marker_where_it_lists_aged_runs(self):
        manifest = json.loads((BENCH / "runs.json").read_text())
        listed = 0
        for record in manifest["runs"]:
            if "aged_runs" not in record:
                continue
            listed += 1
            marks = self.marks(BENCH / record["run_id"])
            self.assertEqual({r["run_id"]: r["status"] for r in record["aged_runs"]}, marks)
        self.assertGreater(listed, 0, "no bench record lists its aged runs")


if __name__ == "__main__":
    unittest.main()
