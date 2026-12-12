"""The committed evidence of the F key pressed in the live panel (evidence/fkey-panel/).

tests/guest/fkey_panel.py writes two kinds of folder:

  browser-checks-*  the real panel in Chromium against lnbridge built on the Mac
                    before and after it answered the CORS preflight (red, then
                    green), and the public replay, where F does nothing.
  twin-*-panel-*    a twin bench run with --wait-for-f: the bench never pressed
                    F; the panel did, and browser/ holds what it showed.

Every bench folder must be in the folder's own runs.json with all checks
passing, and nothing in it may pair a real clock with the virtual one.
"""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "guest"))

from bench import ENDED, STOPPED_BY_BENCH, classify_aged_runs  # noqa: E402

PANEL = ROOT / "evidence" / "fkey-panel"
CLOCK = re.compile(r"\b\d\d:\d\d:\d\d(\.\d+)?\b")


def folders(prefix: str) -> list[Path]:
    return sorted(p for p in PANEL.iterdir() if p.is_dir() and p.name.startswith(prefix)) if PANEL.is_dir() else []


class BrowserChecksTest(unittest.TestCase):
    def test_there_is_a_browser_check(self):
        self.assertGreaterEqual(len(folders("browser-checks-")), 1)

    def test_the_old_bridge_got_no_press_and_the_new_one_got_one(self):
        for folder in folders("browser-checks-"):
            with self.subTest(folder.name):
                presses = json.loads((folder / "cors.json").read_text())["presses"]
                before, after = presses
                self.assertEqual((before["status"], before["post_failed_in_browser"], before["panel"]),
                                 (None, True, "No answer from the bridge."))
                self.assertEqual((after["status"], after["body"]["warpctl_exit"], after["post_failed_in_browser"]),
                                 (200, 0, False))
                self.assertTrue(after["panel"].startswith("Requested at virtual day "), after["panel"])
                bridges = json.loads((folder / "host-bridges.json").read_text())
                self.assertEqual([b["warpctl_runs"] for b in bridges["bridges"]], [0, 1])
                self.assertEqual(bridges["playwright_exit"], 0)
                self.assertEqual(json.loads((folder / "cors.json").read_text())["page_origin"][:17],
                                 "http://localhost:")
                for name in ("cors-before.png", "cors-after.png", "replay-press.png"):
                    self.assertTrue((folder / name).is_file(), name)

    def test_the_replay_has_no_f(self):
        for folder in folders("browser-checks-"):
            with self.subTest(folder.name):
                replay = json.loads((folder / "replay.json").read_text())
                self.assertEqual(replay["stream_state"], "REPLAY")
                self.assertEqual((replay["fkey_blocks"], replay["fixed_build_buttons"], replay["swap_requests_sent"]),
                                 (0, 0, 0))


class PanelBenchTest(unittest.TestCase):
    def manifest(self) -> dict:
        return {r["run_id"]: r for r in json.loads((PANEL / "runs.json").read_text())["runs"]}

    def test_a_panel_press_reached_warpd_and_the_restart_ran_the_fixed_build(self):
        runs = folders("twin-fkey-panel-")
        self.assertGreaterEqual(len(runs), 1, "want a bench where the panel pressed F")
        manifest = self.manifest()
        for folder in runs:
            with self.subTest(folder.name):
                record = manifest[folder.name]
                self.assertEqual((record["rc"], record["fkey"], record["f_mode"]), (0, True, "wait-for-f"))
                self.assertTrue(all(c["pass"] for c in record["checks"]))
                self.assertGreaterEqual(len(record["checks"]), 30)
                fkey = json.loads((folder / "fkey.json").read_text())
                self.assertEqual((fkey["pressed"], fkey["pressed_by"], fkey["from"]),
                                 (True, "outside the bench", "lnbridge.err"))
                # The bridge ran warpctl once in the whole bench, and that run is the one recorded.
                self.assertEqual(fkey["bridge_swaps_at_end"], [{"warpctl_exit": 0, "message": fkey["body"]["message"]}])
                answers = json.loads((folder / "browser" / "answers.json").read_text())
                self.assertTrue(answers["guest_date_hidden_in_screenshots"])
                self.assertEqual([p["status"] for p in answers["presses"]], [403, 403, 200])
                self.assertEqual([p["sent"] for p in answers["presses"]],
                                 ["no token header", "a wrong token (64 zeros)", "the bench token"])
                # The panel's 200 and the bridge's one warpctl run carry the same words, virtual day
                # included: the F that reached warpd is the panel's press.
                self.assertEqual(answers["presses"][2]["body"], fkey["body"])
                restart = answers["restart"]
                binaries = record["binary_sha256"]
                self.assertEqual(restart["aged_exe"], binaries["ventd-fixed"][:12])
                self.assertEqual(answers["before"]["aged_exe"], binaries["ventd"][:12])
                self.assertEqual(restart["panel"], f"Restarted on the fixed build. SHA-256 prefix "
                                 f"{restart['fixed_prefix']}, was {restart['faulty_prefix']}.")
                self.assertEqual(json.loads((folder / "browser" / "run.json").read_text())["playwright_exit"], 0)
                for name in ("red-no-token.png", "red-wrong-token.png", "press-ready.png", "press.png",
                             "restart.png"):
                    self.assertTrue((folder / "browser" / name).is_file(), name)

    def test_every_panel_bench_is_complete(self):
        manifest = self.manifest() if (PANEL / "runs.json").exists() else {}
        for folder in folders("twin-"):
            with self.subTest(folder.name):
                self.assertIn(folder.name, manifest)
                self.assertEqual(manifest[folder.name]["rc"], 0)
                for name in ("frames.jsonl", "frame-kinds.json", "snapshot.json", "slog2.txt", "fkey.json",
                             "teardown.txt", "placement.txt", "abilities.txt", "intruder.json", "heartbeat.json",
                             "aged.exits", "aged.builds", "slm.log"):
                    self.assertTrue((folder / name).is_file(), name)
                self.assertNotIn("date", json.loads((folder / "snapshot.json").read_text()))
                marks = classify_aged_runs(sorted(p.stem for p in folder.glob("bench-aged-*.jsonl")),
                                           (folder / "aged.exits").read_text())
                self.assertTrue(marks and all(st in (ENDED, STOPPED_BY_BENCH) for _, st in marks), marks)
                for line in (folder / "slog2.txt").read_text().splitlines():
                    self.assertIsNone(CLOCK.search(line), line)
        for run_id in manifest:
            self.assertTrue((PANEL / run_id).is_dir(), run_id)

    def test_no_browser_record_carries_a_clock(self):
        for path in PANEL.rglob("*.json") if PANEL.is_dir() else []:
            with self.subTest(str(path.relative_to(PANEL))):
                self.assertIsNone(CLOCK.search(path.read_text()), path.name)


if __name__ == "__main__":
    unittest.main()
