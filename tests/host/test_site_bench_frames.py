"""The panel's recorded bench frames match the committed evidence,
and the copier refuses a guest date frame."""

import json
import tempfile
import unittest
from pathlib import Path

from web.site.scripts import bench_evidence

ROOT = Path(__file__).resolve().parents[2]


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

if __name__ == "__main__":
    unittest.main()
