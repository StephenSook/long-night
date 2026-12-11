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


if __name__ == "__main__":
    unittest.main()
