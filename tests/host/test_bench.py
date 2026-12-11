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

from bench import (ENDED, STOPPED_BY_BENCH, classify_aged_runs, dirty_bench_files,  # noqa: E402
                   placement_problems, teardown_text)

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


class PlacementTest(unittest.TestCase):
    def committed(self):
        return (BENCH / "bench-20261211T044959Z" / "placement.txt").read_text()

    def test_the_committed_placement_matches_the_plan(self):
        self.assertEqual(placement_problems(self.committed()), [])

    def test_a_wrong_priority_or_runmask_is_reported(self):
        text = self.committed()
        wrong_prio = text.replace("tmp/ln-bench/bin/ventd        45f", "tmp/ln-bench/bin/ventd        44f", 1)
        self.assertEqual(len(placement_problems(wrong_prio)), 1, placement_problems(wrong_prio))
        wrong_mask = text.replace("Runmask     : 0x00000004", "Runmask     : 0x0000000f", 1)
        self.assertIn("lnbridge", " ".join(placement_problems(wrong_mask)))

    def test_a_missing_program_is_reported(self):
        blocks = self.committed().split("\n\n")
        without = "\n\n".join(b for b in blocks if not b.startswith("lnwatch"))
        self.assertIn("lnwatch", " ".join(placement_problems(without)))


class CleanTreeTest(unittest.TestCase):
    def test_the_bench_inputs_are_checked_for_uncommitted_changes(self):
        # dirty_bench_files() asks git about exactly the files the bench uploads
        # or runs; on a clean checkout it reports none.
        self.assertIsInstance(dirty_bench_files(), list)
        target = ROOT / "config" / "slm" / "longnight.xml"
        original = target.read_text()
        try:
            target.write_text(original.replace("45f", "44f", 1))
            self.assertIn("config/slm/longnight.xml", dirty_bench_files())
        finally:
            target.write_text(original)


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

    def test_committed_evidence_pairs_no_real_clock_with_the_virtual_one(self):
        # The live stream may carry real_ms and guest_date; nothing committed or
        # published may, and no count that grows with real time (heartbeats,
        # dates, breaths, total frames) is kept either.
        public = [p for root in (ROOT / "evidence", ROOT / "web" / "site" / "public")
                  for p in root.rglob("*") if p.is_file()]
        self.assertGreater(len(public), 0)
        for path in public:
            text = path.read_text(encoding="utf-8", errors="replace")
            for key in ('"guest_date"', '"real_ms"'):
                self.assertNotIn(key, text, path.relative_to(ROOT).as_posix())
        for folder in sorted(p for p in BENCH.iterdir() if p.is_dir()):
            with self.subTest(folder.name):
                kinds = {json.loads(line)["event"] for line in (folder / "frames.jsonl").read_text().splitlines()}
                self.assertLessEqual(kinds, {"hello", "twin", "fault", "watchdog"})
                self.assertFalse((folder / "frame-counts.json").exists())
                seen = json.loads((folder / "frame-kinds.json").read_text())
                self.assertTrue(seen and all(v is True for v in seen.values()), seen)
                self.assertNotIn("date", json.loads((folder / "snapshot.json").read_text()))
        for record in json.loads((BENCH / "runs.json").read_text())["runs"]:
            self.assertNotIn("frames", record)

    def test_the_panel_never_reads_the_real_time_clock(self):
        # The panel draws breaths from seq and value; real_ms is parsed, never shown.
        panel = (ROOT / "web" / "site" / "src" / "panel.ts").read_text()
        self.assertNotIn("real_ms", panel)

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
