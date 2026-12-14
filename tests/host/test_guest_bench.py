"""Check the bench's process and watchdog evidence without a live guest."""
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "guest"))

import bench  # noqa: E402
import output_controls as controls  # noqa: E402


class ProcessTest(unittest.TestCase):
    def test_empty_matches_require_a_valid_process_list(self):
        for rc, text in [(125, ""), (1, "1 procnto"), (0, ""), (0, "pid args\n")]:
            with self.subTest(rc=rc, text=text), mock.patch.object(bench, "sh", return_value=(rc, text)):
                with self.assertRaisesRegex(SystemExit, "pidin"):
                    bench.bench_processes()
        with mock.patch.object(bench, "sh", return_value=(0, "pid args\n  1 procnto\n")):
            self.assertEqual(bench.bench_processes(), [])
        row = f"123 {bench.B}/bin/lnwatch"
        with mock.patch.object(bench, "sh", return_value=(0, row)):
            self.assertEqual(bench.bench_processes(), [row])

    def test_failed_query_still_cleans_up(self):
        def sh(cmd):
            return (125, "") if "pidin" in cmd else (0, "")

        with mock.patch.object(bench, "sh", side_effect=sh) as command, mock.patch.object(bench, "TOKEN_FILE") as token:
            with self.assertRaisesRegex(SystemExit, "pidin"):
                bench.stop()
            token.unlink.assert_called_once()
            self.assertIn(bench.KEY, command.call_args.args[0])


class WatchdogTest(unittest.TestCase):
    def test_watchdog_ready_and_stale_are_both_required(self):
        folder = ROOT / "evidence/fkey-panel/twin-fkey-panel-20261212T030730Z"
        text = (folder / "slog2.txt").read_text()
        results = dict(controls.slog2_all(text))
        self.assertTrue(all(results.values()))
        for piece in ("ready: pid", "rt copy heartbeat FRESH -> STALE"):
            with self.subTest(piece=piece):
                changed = "\n".join(line for line in text.splitlines() if piece not in line)
                self.assertFalse(dict(controls.slog2_all(changed))[controls.LNWATCH])
                self.assertIn(piece, controls.SLOG2_PIECES)
        cases = controls.run("slog2", {"slog2": text, "recorded": results})
        self.assertTrue(all(case["as_expected"] for case in cases))
