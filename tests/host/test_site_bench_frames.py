"""The panel's recorded bench frames match the committed evidence, the
copier refuses a guest date frame, and the F-key bench's added facts come
only from its own records."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from web.site.scripts import bench_evidence

ROOT = Path(__file__).resolve().parents[2]
FKEY_ID = "twin-fkey-panel-20261212T030730Z"
FKEY_DIR = ROOT / "evidence/fkey-panel" / FKEY_ID


class BenchFrames(unittest.TestCase):
    def test_committed_frames_match_the_benches(self):
        self.assertEqual(bench_evidence.OUTPUT.read_bytes(), bench_evidence.build(),
                         "Run python3 -m web.site.scripts.bench_evidence from the repository root.")

    def test_keeps_state_frames_only_and_no_guest_date(self):
        index = json.loads(bench_evidence.OUTPUT.read_text())
        self.assertGreaterEqual(len(index["benches"]), 2)
        for bench in index["benches"]:
            kinds = [frame["event"] for frame in bench["frames"]]
            self.assertEqual(kinds[0], "hello")
            self.assertLessEqual(set(kinds), set(bench_evidence.STATE))
            self.assertNotIn("guest_date", json.dumps(bench["frames"]))
            self.assertEqual(bench["frames_sha256"], bench_evidence.sha256((ROOT / bench["source"]).read_bytes()))

    def test_refuses_a_guest_date_frame(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        folder = tmp / "evidence/bench/bench-x"
        folder.mkdir(parents=True)
        hello = {"event": "hello", "data": {"v": 1, "boot_id": "b", "guest_uname": "QNX test\n"}}
        date = {"event": "date", "data": {"v": 1, "guest_date": "Fri Dec 11 06:53:11 UTC 2026\n"}}
        (folder / "frames.jsonl").write_text(json.dumps(hello) + "\n" + json.dumps(date) + "\n")
        config = tmp / "benches.json"
        config.write_text(json.dumps([{"id": "bench-x", "title": "x", "dir": "evidence/bench/bench-x"}]))
        with self.assertRaisesRegex(ValueError, "guest date frame may not be published"):
            bench_evidence.build(config, tmp)


class FKeyDefault(unittest.TestCase):
    """The F-key bench is the panel's default, and every fact it adds is read from its records."""

    def setUp(self):
        self.index = json.loads(bench_evidence.OUTPUT.read_text())
        self.bench = self.index["benches"][0]

    def test_the_fkey_bench_is_the_default_and_first(self):
        self.assertEqual(self.index["default"], FKEY_ID)
        self.assertEqual([bench["id"] for bench in self.index["benches"]],
                         [FKEY_ID, "bench-20261211T065311Z", "ln-t1-20261211T073206Z"])

    def test_the_press_comes_from_the_bridge_and_panel_records(self):
        fkey = self.bench["fkey"]
        self.assertEqual(fkey["source"], f"evidence/fkey-panel/{FKEY_ID}/fkey.json")
        self.assertEqual(fkey["panel_source"], f"evidence/fkey-panel/{FKEY_ID}/browser/answers.json")
        self.assertEqual(fkey["status"], 200)
        self.assertEqual(fkey["virtual_day"], "25.534722")
        self.assertEqual(fkey["answer"], "Requested at virtual day 25.534722. The aged copy's next start runs the fixed build.")
        self.assertEqual(fkey["refused"], 4)

    def test_each_aged_run_is_read_from_its_own_log(self):
        first, second = self.bench["aged_runs"]
        keys = ("run_id", "build", "binary", "exe_sha256", "pid", "exit", "outcome", "events", "event_sha256",
                "end_day", "horizon_day", "status")
        self.assertEqual({key: first[key] for key in keys},
                         {"run_id": "bench-aged-1-20261212T030821Z", "build": "faulty", "binary": "ventd",
                          "exe_sha256": "874e24e4a154", "pid": 11059230, "exit": 3, "outcome": "FAIL_DETECTED",
                          "events": 8194,
                          "event_sha256": "b7fa115f14a21f4d1e9f37e0faf34802dbd7a0b5318f150ef624bad4c4d11ddb",
                          "end_day": "170.666667", "horizon_day": None, "status": "ENDED"})
        self.assertEqual(first["forecast"], {
            "source": f"evidence/fkey-panel/{FKEY_ID}/forecast-bench-aged-1-20261212T030821Z.json",
            "cutoff_day": 20, "low": 170.666667, "high": 170.666667, "label": "uncalibrated"})
        self.assertEqual({key: second[key] for key in keys + ("forecast",)},
                         {"run_id": "bench-aged-2-20261212T030842Z", "build": "fixed", "binary": "ventd-fixed",
                          "exe_sha256": "bef66bcd220d", "pid": 11280414, "exit": 0, "outcome": "NO_FAILURE",
                          "events": 7305,
                          "event_sha256": "357f1adaebf26de8c14e5acaa889ba03ce96ec3f60ad527c10cf36e85c51e613",
                          "end_day": "3652.000000", "horizon_day": 3652, "status": "ENDED", "forecast": None})

    def test_the_older_benches_add_nothing(self):
        for bench in self.index["benches"][1:]:
            self.assertNotIn("fkey", bench)
            self.assertNotIn("aged_runs", bench)


class FKeyRefusals(unittest.TestCase):
    """A copy of the F-key bench with one record changed is refused, so the panel never tells a story the records do not back."""

    def copy(self, default=None):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        target = tmp / "evidence/fkey-panel" / FKEY_ID
        shutil.copytree(FKEY_DIR, target)
        shutil.copy(ROOT / "evidence/fkey-panel/runs.json", tmp / "evidence/fkey-panel/runs.json")
        entry = {"id": FKEY_ID, "title": "F", "dir": f"evidence/fkey-panel/{FKEY_ID}", "profile": "fkey",
                 "receipts": "evidence/fkey-panel/runs.json"}
        config = tmp / "benches.json"
        config.write_text(json.dumps({"default": default or FKEY_ID, "benches": [entry]}))
        return tmp, target, config

    def test_the_untouched_copy_builds(self):
        tmp, _, config = self.copy()
        bench = json.loads(bench_evidence.build(config, tmp))["benches"][0]
        self.assertEqual(bench["fkey"]["virtual_day"], "25.534722")
        self.assertEqual(bench["aged_runs"][1]["horizon_day"], 3652)

    def test_refuses_a_press_recorded_after_the_fault(self):
        tmp, target, config = self.copy()
        lines = (target / "slog2.txt").read_text().splitlines()
        swap = next(index for index, line in enumerate(lines) if "swap:" in line)
        moved = lines[:swap] + lines[swap + 1:]
        fail = next(index for index, line in enumerate(moved) if "logged fail" in line)
        moved.insert(fail + 1, lines[swap])
        (target / "slog2.txt").write_text("\n".join(moved) + "\n")
        with self.assertRaisesRegex(ValueError, "before the fault"):
            bench_evidence.build(config, tmp)

    def test_refuses_a_fault_hash_that_is_not_the_runs_own(self):
        tmp, target, config = self.copy()
        frames = (target / "frames.jsonl").read_text().replace("b7fa115f14a21f4d", "0" * 16)
        (target / "frames.jsonl").write_text(frames)
        with self.assertRaisesRegex(ValueError, "event hash"):
            bench_evidence.build(config, tmp)

    def test_refuses_a_restart_on_a_binary_the_build_record_does_not_name(self):
        tmp, target, config = self.copy()
        (target / "aged.builds").write_text("aged run 1 build faulty\naged run 2 build faulty\n")
        with self.assertRaisesRegex(ValueError, "exe_sha256"):
            bench_evidence.build(config, tmp)

    def test_refuses_a_changed_log_byte(self):
        tmp, target, config = self.copy()
        log = target / "bench-aged-2-20261212T030842Z.jsonl"
        log.write_bytes(log.read_bytes().replace(b'"tick":8640000}', b'"tick":8640001}', 1))
        with self.assertRaisesRegex(ValueError, "normalized_sha256 mismatch"):
            bench_evidence.build(config, tmp)

    def test_refuses_a_fixed_run_that_did_not_exit_cleanly(self):
        tmp, target, config = self.copy()
        exits = (target / "aged.exits").read_text().replace("pid 11280414 exit 0", "pid 11280414 exit 1")
        (target / "aged.exits").write_text(exits)
        with self.assertRaisesRegex(ValueError, "exit"):
            bench_evidence.build(config, tmp)

    def test_a_default_given_as_an_unlisted_fkey_folder_is_added_first(self):
        tmp, target, _ = self.copy()
        newer = tmp / "evidence/fkey-final-x" / FKEY_ID
        shutil.copytree(target, newer)
        shutil.copy(tmp / "evidence/fkey-panel/runs.json", tmp / "evidence/fkey-final-x/runs.json")
        hello = {"event": "hello", "data": {"v": 1, "boot_id": "b", "guest_uname": "QNX test\n"}}
        older = tmp / "evidence/bench/bench-x"
        older.mkdir(parents=True)
        (older / "frames.jsonl").write_text(json.dumps(hello) + "\n")
        config = tmp / "benches.json"
        config.write_text(json.dumps({"default": f"evidence/fkey-final-x/{FKEY_ID}",
                                      "benches": [{"id": "bench-x", "title": "x", "dir": "evidence/bench/bench-x"}]}))
        index = json.loads(bench_evidence.build(config, tmp))
        self.assertEqual(index["default"], FKEY_ID)
        self.assertEqual([bench["id"] for bench in index["benches"]], [FKEY_ID, "bench-x"])
        newest = index["benches"][0]
        self.assertEqual(newest["source"], f"evidence/fkey-final-x/{FKEY_ID}/frames.jsonl")
        self.assertEqual(newest["checks"]["source"], "evidence/fkey-final-x/runs.json")
        self.assertEqual(newest["title"], "F key, then the fixed build to virtual day 3,652")
        self.assertEqual([record["name"] for record in newest["records"]], ["slm.log", "aged.builds", "aged.exits", "slog2.txt"])

    def test_refuses_an_unknown_default(self):
        tmp, _, config = self.copy(default="no-such-bench")
        with self.assertRaisesRegex(ValueError, "default"):
            bench_evidence.build(config, tmp)


if __name__ == "__main__":
    unittest.main()
