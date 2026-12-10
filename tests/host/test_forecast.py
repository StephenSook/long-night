import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from host.forecast import calibrate, forecast, samples_before
from host.refmodel import DAY_NS, HOUR_NS, events

ROOT = Path(__file__).resolve().parents[2]


class ForecastTest(unittest.TestCase):
    def test_exact_growth_has_zero_width(self):
        samples, capacity = samples_before(events("ward-quiet"), 20)
        self.assertEqual(len(samples), 481)
        self.assertEqual(samples[-1], (20 * DAY_NS, 480))
        for iid in (False, True):
            result = forecast(samples, capacity, iid=iid, resamples=100)
            self.assertEqual(result.day, 4096 / 24)
            self.assertEqual((result.low, result.high), (result.day, result.day))

    def test_cutoff_ignores_later_occupancy(self):
        records = list(events("ward-seeded", 1))
        early, capacity = samples_before(records, 20)
        truncated = [r for r in records if r["vns"] <= 20 * DAY_NS]
        self.assertEqual((early, capacity), samples_before(truncated, 20))

    def test_seeded_forecast_repeats_and_block_interval_is_wider(self):
        samples, capacity = samples_before(events("ward-seeded", 1), 20)
        block = forecast(samples, capacity, seed=26, resamples=500)
        self.assertEqual(block, forecast(samples, capacity, seed=26, resamples=500))
        self.assertNotEqual(block, forecast(samples, capacity, seed=27, resamples=500))
        iid = forecast(samples, capacity, seed=26, resamples=500, iid=True)
        self.assertEqual(block.day, iid.day)
        self.assertGreater(block.high - block.low, iid.high - iid.low)

    def test_planted_iid_undercoverage(self):
        # Fast CI control. The CLI runs the full 200 seeds and 10,000 draws
        # per seed and method, so this test makes no full-coverage claim.
        block, iid = calibrate(seeds=32, resamples=199)
        self.assertLess(iid / 32, 0.93, f"iid hits: {iid}/32")
        self.assertGreater(block, iid, f"block hits: {block}/32, iid hits: {iid}/32")

    def test_rejects_flat_growth_and_duplicate_times(self):
        with self.assertRaisesRegex(ValueError, "positive growth"):
            forecast([(x * HOUR_NS, 0) for x in range(4)], 4096)
        with self.assertRaisesRegex(ValueError, "strictly increasing"):
            forecast([(0, 0), (1, 1), (1, 2)], 4096)

    def test_cli_labels_interval_uncalibrated(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "samples.jsonl"
            records = [r for r in events("ward-quiet") if r["vns"] <= 4 * HOUR_NS]
            path.write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
            command = [sys.executable, str(ROOT / "host/forecast.py"), str(path)]
            result = subprocess.run(command, capture_output=True, text=True, check=True)
            self.assertIn("day 170.666667", result.stdout)
            self.assertIn("(uncalibrated)", result.stdout)
