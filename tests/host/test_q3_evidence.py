"""The committed evidence of the twin bench, the fault tests, the boot check and the ability drop.

Each folder must carry what its runner checked, and nothing that pairs a real
clock with the virtual one (licence 4.6(i)): no slog2 timestamps, no guest
dates, no real-time breath fields, no counts of real-time frames. No file may
hold the bench's secret swap token (it never leaves .private/ or the guest's
root-only folder, and both copies are removed at teardown).
"""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "guest"))

from ability import checks as ability_checks  # noqa: E402
from bench import ENDED, STOPPED_BY_BENCH, classify_aged_runs  # noqa: E402

EVIDENCE = ROOT / "evidence"
CLOCK = re.compile(r"\b\d\d:\d\d:\d\d(\.\d+)?\b")


def folders(name: str) -> list[Path]:
    root = EVIDENCE / name
    return sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []


class TwinBenchEvidenceTest(unittest.TestCase):
    def test_each_twin_bench_is_complete_and_passed(self):
        runs = folders("twin-bench")
        self.assertGreaterEqual(len(runs), 2, "want the F-key bench and the red no-F bench")
        manifest = {r["run_id"]: r for r in json.loads((EVIDENCE / "twin-bench" / "runs.json").read_text())["runs"]}
        for folder in runs:
            with self.subTest(folder.name):
                record = manifest[folder.name]
                self.assertEqual(record["rc"], 0)
                self.assertTrue(all(c["pass"] for c in record["checks"]))
                self.assertGreaterEqual(len(record["checks"]), 30)
                for name in ("frames.jsonl", "frame-kinds.json", "snapshot.json", "slog2.txt", "fkey.json",
                             "teardown.txt", "placement.txt", "abilities.txt", "intruder.json", "heartbeat.json",
                             "aged.exits", "aged.builds", "slm.log"):
                    self.assertTrue((folder / name).is_file(), name)
                kinds = {json.loads(line)["event"] for line in (folder / "frames.jsonl").read_text().splitlines()}
                self.assertLessEqual(kinds, {"hello", "twin", "fault", "watchdog"})
                self.assertNotIn("date", json.loads((folder / "snapshot.json").read_text()))

    def test_the_teardown_marks_agree_with_the_exit_records(self):
        for folder in folders("twin-bench"):
            with self.subTest(folder.name):
                logs = sorted(p.stem for p in folder.glob("bench-aged-*.jsonl"))
                marks = classify_aged_runs(logs, (folder / "aged.exits").read_text())
                text = (folder / "teardown.txt").read_text()
                for run_id, status in marks:
                    self.assertIn(f"{run_id}: {status}.", text)
                self.assertTrue(all(st in (ENDED, STOPPED_BY_BENCH) for _, st in marks), marks)

    def test_slog2_lines_carry_no_time(self):
        for folder in folders("twin-bench"):
            with self.subTest(folder.name):
                lines = (folder / "slog2.txt").read_text().splitlines()
                self.assertTrue(lines)
                for line in lines:
                    self.assertRegex(line, r"^(warpd|lnwatch)\.\d+ \S")
                    self.assertIsNone(CLOCK.search(line), line)


class FaultEvidenceTest(unittest.TestCase):
    def test_each_process_has_a_green_and_a_red(self):
        records = json.loads((EVIDENCE / "bench-faults" / "runs.json").read_text())["runs"]
        seen = {(r["target"], r["repair"]) for r in records if r["rc"] == 0}
        for target in ("lnwatch", "lnbridge", "rt"):
            self.assertIn((target, "restart"), seen, target)
            self.assertIn((target, "none"), seen, target)

    def test_each_result_names_its_checks(self):
        for folder in folders("bench-faults"):
            with self.subTest(folder.name):
                result = json.loads((folder / "result.json").read_text())
                self.assertEqual(result["rc"], 0)
                self.assertTrue(result["checks"] and all(c["pass"] for c in result["checks"]))
                self.assertEqual(result["repair"] == "none", "-red-" in folder.name)


class BootAndAbilityEvidenceTest(unittest.TestCase):
    def test_the_boot_check_has_a_green_and_two_reds(self):
        runs = json.loads((EVIDENCE / "boot" / "runs.json").read_text())["runs"]
        passed = {r["expect"]: r["exit"] for r in runs if r["pass"]}
        self.assertEqual(passed, {"pass": 0, "warp-missing": 11, "not-our-image": 10})

    def test_the_ability_drop_has_a_red_and_a_green(self):
        results = list((EVIDENCE / "ability").glob("*/result.json"))
        self.assertTrue(results)
        for path in results:
            result = json.loads(path.read_text())
            self.assertEqual(result["rc"], 0)
            expected = ability_checks((path.parent / "red.txt").read_text(),
                                      (path.parent / "green.txt").read_text())
            self.assertEqual({name.split(":")[0] for name, _ in expected}, {"red", "green"})
            self.assertCountEqual([c["name"] for c in result["checks"]], [name for name, _ in expected])
            self.assertTrue(all(ok for _, ok in expected))
            self.assertTrue(all(c["pass"] is True for c in result["checks"]))


class NoTokenTest(unittest.TestCase):
    def test_no_committed_file_holds_a_swap_token(self):
        # The token is 64 hex digits; so is every SHA-256 in the evidence. A
        # token can only appear beside the header name or in a token file.
        walked = 0
        for path in EVIDENCE.rglob("*"):
            if path.is_file():
                walked += 1
                text = path.read_text(errors="replace")
                self.assertNotIn("X-Swap-Token", text, path)
                self.assertNotIn("swap-token", path.name, path)
        self.assertGreater(walked, 100)


if __name__ == "__main__":
    unittest.main()
