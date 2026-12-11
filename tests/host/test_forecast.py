import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from host.forecast import _Calibration, _wilson_95, calibrate, forecast, main, samples_before
from host.refmodel import DAY_NS, HOUR_NS, events

ROOT = Path(__file__).resolve().parents[2]
DEV_START = 10_000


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
        records = list(events("ward-seeded", DEV_START))
        early, capacity = samples_before(records, 20)
        truncated = [r for r in records if r["vns"] <= 20 * DAY_NS]
        self.assertEqual((early, capacity), samples_before(truncated, 20))

    def test_seeded_forecast_repeats_and_block_interval_is_wider(self):
        samples, capacity = samples_before(events("ward-seeded", DEV_START), 20)
        block = forecast(samples, capacity, seed=26, resamples=500)
        self.assertEqual(block, forecast(samples, capacity, seed=26, resamples=500))
        self.assertNotEqual(block, forecast(samples, capacity, seed=27, resamples=500))
        iid = forecast(samples, capacity, seed=26, resamples=500, iid=True)
        self.assertEqual(block.day, iid.day)
        self.assertGreater(block.high - block.low, iid.high - iid.low)

    def test_planted_iid_undercoverage(self):
        block, iid = calibrate(seeds=32, resamples=199, start_seed=DEV_START)
        self.assertLess(iid / 32, 0.93, f"iid hits: {iid}/32")
        self.assertGreater(block, iid, f"block hits: {block}/32, iid hits: {iid}/32")

    def test_rejects_flat_growth_and_duplicate_times(self):
        with self.assertRaisesRegex(ValueError, "positive growth"):
            forecast([(x * HOUR_NS, 0) for x in range(4)], 4096)
        with self.assertRaisesRegex(ValueError, "strictly increasing"):
            forecast([(0, 0), (1, 1), (1, 2)], 4096)

    def test_rejects_invalid_inputs(self):
        samples = [(0, 0), (HOUR_NS, 1), (2 * HOUR_NS, 2)]
        for edits in ({"resamples": 0}, {"resamples": 1.5}, {"block_hours": 0},
                      {"block_hours": float("nan")}):
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                forecast(samples, 3, **edits)
        for capacity in (0, 2, 3.5):
            with self.subTest(capacity=capacity), self.assertRaises(ValueError):
                forecast(samples, capacity)
        for bad in ((-1, 0), (0, -1), (0, 0.5)):
            with self.subTest(sample=bad), self.assertRaises(ValueError):
                forecast([bad, *samples[1:]], 3)

    def test_calibration_exit_status(self):
        for hits, rc in ((185, 1), (186, 0), (194, 0), (195, 1)):
            with (self.subTest(hits=hits),
                  patch("host.forecast._calibration", return_value=_Calibration(hits, 100, 1.25)),
                  patch("sys.argv", ["forecast.py", "--calibrate"]),
                  patch("builtins.print") as output):
                self.assertEqual(main(), rc)
                self.assertIn("UNCALIBRATED" if rc else "PASS", output.call_args_list[0].args[0])
                self.assertIn("Wilson 95% interval", output.call_args_list[1].args[0])
                output.assert_any_call("mean interval width: 1.250000 days")

    def test_wilson_interval_in_percent(self):
        low, high = _wilson_95(190, 200)
        self.assertEqual((round(low * 100, 2), round(high * 100, 2)), (91.04, 97.26))

    def test_cli_labels_interval_uncalibrated(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "samples.jsonl"
            records = [r for r in events("ward-quiet") if r["vns"] <= 4 * HOUR_NS]
            path.write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
            command = [sys.executable, str(ROOT / "host/forecast.py"), str(path)]
            result = subprocess.run(command, capture_output=True, text=True, check=True)
            self.assertIn("day 170.666667", result.stdout)
            self.assertIn("(uncalibrated)", result.stdout)


@unittest.skipUnless(os.environ.get("LONGNIGHT_SLOW_TESTS") == "1",
                     "slow: set LONGNIGHT_SLOW_TESTS=1")
class SlowForecastTest(unittest.TestCase):
    def test_coverage_on_small_development_sample(self):
        # The statistical pass band applies to the 200-seed run.
        block, iid = calibrate(seeds=32, start_seed=DEV_START)
        self.assertGreaterEqual(block, 28, f"block hits: {block}/32")
        self.assertGreater(block, iid, f"block hits: {block}/32, iid hits: {iid}/32")
