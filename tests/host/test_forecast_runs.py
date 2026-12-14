"""The on-target forecast: engine/run_counted.py --forecast and forecast_of_log().

forecast_of_log() runs host/forecast.py on a run's own log, using only the
table samples up to the cutoff day, and says whether the run's failure day
lies inside the interval. These tests use a log written from the host model
for a seed outside the pre-registered set, so no registered seed's forecast
is computed before its run.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from engine.run_counted import forecast_of_log  # noqa: E402
from host.refmodel import DAY_NS, events  # noqa: E402

SEED = 30001  # not in scenarios/runs/forecast.json


class ForecastOfLogTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        records = list(events("ward-seeded", SEED))
        self.failure = records[-1]["vns"]
        header = {"type": "header", "scenario": "ward-seeded", "seed": SEED}
        footer = {"type": "result", "outcome": "FAIL_DETECTED", "failure_vns": self.failure, "events": len(records)}
        self.log = Path(self.dir.name) / "ward.jsonl"
        self.log.write_text("".join(json.dumps(r) + "\n" for r in [header, *records, footer]))

    def test_the_forecast_reads_the_log_and_judges_the_failure_day(self):
        f = forecast_of_log(self.log, SEED, 20, 2000)
        self.assertEqual(f["failure_day"], round(self.failure / DAY_NS, 6))
        self.assertLessEqual(f["low"], f["point_day"])
        self.assertLessEqual(f["point_day"], f["high"])
        self.assertEqual(f["hit"], f["low"] <= f["failure_day"] <= f["high"])
        self.assertEqual(f["label"], "uncalibrated")
        self.assertEqual(f, forecast_of_log(self.log, SEED, 20, 2000))  # seeded: the same twice

    def test_only_samples_up_to_the_cutoff_are_used(self):
        # Cutting the log after day 20 must not change the forecast.
        lines = self.log.read_text().splitlines()
        kept = [lines[0]] + [l for l in lines[1:-1] if json.loads(l)["vns"] <= 20 * DAY_NS] + [lines[-1]]
        short = Path(self.dir.name) / "short.jsonl"
        short.write_text("\n".join(kept) + "\n")
        a, b = forecast_of_log(self.log, SEED, 20, 2000), forecast_of_log(short, SEED, 20, 2000)
        self.assertEqual((a["low"], a["high"], a["point_day"]), (b["low"], b["high"], b["point_day"]))

    def test_the_registered_plan(self):
        plan = json.loads((ROOT / "scenarios" / "runs" / "forecast.json").read_text())
        self.assertEqual(plan["seeds"], [20000, 20001, 20002, 20003, 20004])
        self.assertEqual((plan["cutoff_day"], plan["resamples"], plan["scenario"]), (20, 10000, "ward-seeded"))
        self.assertTrue(set(plan["seeds"]).isdisjoint(range(0, 200)) and set(plan["seeds"]).isdisjoint(range(10000, 10200)))


class CommittedForecastTest(unittest.TestCase):
    def test_the_on_target_forecast_recomputes_and_passes_5_of_5(self):
        # Every committed run verifies against the host model for its seed, and
        # the forecast recomputed from its own log matches the receipt.
        from tools.verify_evidence import passes_window, read_run
        plan = json.loads((ROOT / "scenarios" / "runs" / "forecast.json").read_text())
        manifest = json.loads((ROOT / "evidence" / "forecast-on-target" / "runs.json").read_text())
        runs = [r for r in manifest["runs"] if r.get("run_kind") == "forecast"]
        self.assertEqual([r["seed"] for r in runs], plan["seeds"])
        for record in runs:
            with self.subTest(seed=record["seed"]):
                log = ROOT / record["log"]
                run = read_run(log)
                self.assertEqual((run.scenario, run.seed), ("ward-seeded", record["seed"]))
                self.assertTrue(passes_window(run))
                self.assertEqual(record["runner_verdict"], "COUNTED")
                again = forecast_of_log(log, record["seed"], plan["cutoff_day"], plan["resamples"])
                self.assertEqual(again, record["forecast"])
                self.assertTrue(again["hit"])


def FIRST_TICK_LATER(text: str) -> str:
    """Move the first virtual hour's two events (an alarm_add and a table_used) 1 ns later."""
    return text.replace(":3600000000000}", ":3600000000001}")


def REHASH_FOOTER(text: str) -> str:
    """Rewrite the log's own footer hash to match its (edited) events."""
    import hashlib
    from tools.verify_evidence import canonical_event
    lines = text.splitlines()
    records = [json.loads(line) for line in lines]
    events = [r for r in records if r.get("type") == "event"]
    footer = dict(records[-1], normalized_sha256=hashlib.sha256(b"\n".join(map(canonical_event, events))).hexdigest())
    lines[-1] = json.dumps(footer, sort_keys=True, separators=(",", ":"))
    return "\n".join(lines) + "\n"


class VerifyForecastTest(unittest.TestCase):
    """tools/verify_evidence.py --forecast: the judge's check of the on-target forecast runs."""

    RUNS = ROOT / "evidence" / "forecast-on-target" / "runs.json"

    def verify(self, runs: Path):
        import subprocess
        return subprocess.run([sys.executable, "-I", str(ROOT / "tools" / "verify_evidence.py"), "--forecast", str(runs)],
                              capture_output=True, text=True, cwd=ROOT)

    def copy(self, *edits, resign=False) -> Path:
        """A copy of the forecast receipts and logs, with the edits applied to the first log.

        resign also rewrites that receipt's log and event hashes, as an editor
        with write access to runs.json would.
        """
        import hashlib
        from tools.verify_evidence import read_run
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        manifest = json.loads(self.RUNS.read_text())
        for i, record in enumerate(manifest["runs"]):
            text = (ROOT / record["log"]).read_text()
            for edit in edits if i == 0 else ():
                changed = edit(text)
                self.assertNotEqual(changed, text)
                text = changed
            log = tmp / Path(record["log"]).name
            log.write_text(text)
            record["log"] = str(log)  # absolute: ROOT / an absolute path is that path
            if i == 0 and resign:
                record["log_sha256"] = hashlib.sha256(log.read_bytes()).hexdigest()
                record["normalized_sha256"] = read_run(log).digest
        runs = tmp / "runs.json"
        runs.write_text(json.dumps(manifest))
        return runs

    def test_the_committed_runs_pass_5_of_5(self):
        res = self.verify(self.RUNS)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("forecast 5/5 failure days inside their 95% interval: PASS", res.stdout)
        self.assertEqual(res.stdout.splitlines()[-1], "verdict: PASS")

    def test_one_tick_moved_fails_on_the_logs_own_hash(self):
        res = self.verify(self.copy(FIRST_TICK_LATER))
        self.assertEqual(res.returncode, 1)
        self.assertIn("seed 20000: the log does not read (normalized_sha256 mismatch): FAIL", res.stdout)
        self.assertIn("forecast 4/5", res.stdout)

    def test_with_the_footer_rehashed_it_fails_on_the_receipt(self):
        res = self.verify(self.copy(FIRST_TICK_LATER, REHASH_FOOTER))
        self.assertEqual(res.returncode, 1)
        self.assertIn("seed 20000: log bytes differ from the runner receipt (log_sha256): FAIL", res.stdout)

    def test_with_the_receipt_rehashed_too_it_fails_on_the_model(self):
        res = self.verify(self.copy(FIRST_TICK_LATER, REHASH_FOOTER, resign=True))
        self.assertEqual(res.returncode, 1)
        self.assertIn("seed 20000: the log is not the host model's run for its seed: FAIL", res.stdout)

    def test_the_plan_needs_distinct_seeds_and_at_least_one_run(self):
        from unittest.mock import patch
        from tools import verify_evidence

        runs = self.copy()
        manifest = json.loads(runs.read_text())
        first = manifest["runs"][0]
        second = dict(first, log=str(runs.parent / "copy.jsonl"))
        Path(second["log"]).write_bytes(Path(first["log"]).read_bytes())
        plan = json.loads(verify_evidence.FORECAST_PLAN.read_text())
        path = runs.parent / "plan.json"
        for records in ([], [first, second]):
            with self.subTest(count=len(records)), patch.object(verify_evidence, "FORECAST_PLAN", path):
                path.write_text(json.dumps(dict(plan, seeds=[r["seed"] for r in records])))
                runs.write_text(json.dumps(dict(manifest, runs=records)))
                with patch("builtins.print"):
                    self.assertFalse(verify_evidence.verify_forecast(runs))

    def test_a_missing_seed_fails(self):
        runs = self.copy()
        manifest = json.loads(runs.read_text())
        manifest["runs"] = manifest["runs"][1:]
        runs.write_text(json.dumps(manifest))
        res = self.verify(runs)
        self.assertEqual(res.returncode, 1)
        self.assertIn("are not the planned seeds", res.stdout)

if __name__ == "__main__":
    unittest.main()
