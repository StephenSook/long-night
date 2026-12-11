"""engine/lnbridge/ln_forecast.py, the guest-side forecast for the live failure card.

It must give exactly host/forecast.py's result for a committed on-target run
(evidence/forecast-on-target/), and read a log that warpd is still writing
(a cut mid-line) without failing.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "engine" / "lnbridge" / "ln_forecast.py"


def run(log: Path, seed: int) -> dict:
    out = subprocess.run([sys.executable, "-I", str(HELPER), "--log", str(log), "--cutoff-day", "20",
                          "--seed", str(seed)], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


class LnForecastTest(unittest.TestCase):
    def test_it_matches_the_committed_on_target_forecast(self):
        runs = json.loads((ROOT / "evidence" / "forecast-on-target" / "runs.json").read_text())["runs"]
        self.assertGreaterEqual(len(runs), 5)
        for record in runs:
            log = ROOT / record["log"]
            want = record["forecast"]
            got = run(log, want["bootstrap_seed"])
            self.assertEqual((got["low"], got["high"], got["point_day"]),
                             (want["low"], want["high"], want["point_day"]), log.name)
            self.assertEqual(got["label"], "uncalibrated")

    def test_a_log_cut_mid_line_reads_its_complete_lines_only(self):
        table = sorted((ROOT / "evidence" / "counted-3" / "table").glob("*.jsonl"))[0]
        data = table.read_bytes()
        with tempfile.TemporaryDirectory() as d:
            cut = Path(d) / "partial.jsonl"
            cut.write_bytes(data[:3_000_000] + b'{"detail":{"used')
            got = run(cut, 0)
        # ward-quiet fills one slot an hour, so the interval has zero width.
        self.assertEqual((got["low"], got["high"]), (170.666667, 170.666667))
        self.assertEqual(got["samples"], 481)


if __name__ == "__main__":
    unittest.main()
