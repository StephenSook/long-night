"""The site's packed guest logs match evidence/counted-3 byte for byte,
and the packer refuses a log that fails its checks."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from web.site.scripts import guest_evidence

ROOT = Path(__file__).resolve().parents[2]


class GuestPack(unittest.TestCase):
    def test_committed_pack_matches_counted_logs(self):
        files = guest_evidence.build()
        self.assertEqual(sorted(files), ["index.json", "none.body.jsonl", "table.body.jsonl", "wrap.body.jsonl"])
        for name, data in files.items():
            self.assertEqual((guest_evidence.OUTPUT / name).read_bytes(), data,
                             "Run python3 -m web.site.scripts.guest_evidence from the repository root.")
        self.assertEqual(sorted(path.name for path in guest_evidence.OUTPUT.iterdir()), sorted(files))

    def test_header_plus_body_is_the_committed_log(self):
        index = json.loads((guest_evidence.OUTPUT / "index.json").read_text())
        runs = 0
        for case in index["cases"]:
            body = (guest_evidence.OUTPUT / case["body"]).read_bytes()
            self.assertEqual(guest_evidence.sha256(body), case["body_sha256"])
            for run in case["runs"]:
                rebuilt = run["header"].encode("utf-8") + b"\n" + body
                self.assertEqual(rebuilt, (ROOT / run["log"]).read_bytes())
                self.assertEqual(guest_evidence.sha256(rebuilt), run["log_sha256"])
                runs += 1
        self.assertEqual(runs, 15)

    def scratch(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(ROOT / "evidence/counted-3", tmp / "evidence/counted-3")
        return tmp

    def test_refuses_a_log_whose_bytes_changed(self):
        tmp = self.scratch()
        log = next((tmp / "evidence/counted-3/wrap").glob("wrap-3-*.jsonl"))
        log.write_bytes(log.read_bytes().replace(b'"tick":0', b'"tick":1', 1))
        with self.assertRaisesRegex(ValueError, "SHA-256 differs from its receipt"):
            guest_evidence.build(tmp / "evidence/counted-3", tmp)

    def test_refuses_a_log_that_has_no_receipt(self):
        tmp = self.scratch()
        first = next((tmp / "evidence/counted-3/table").glob("table-1-*.jsonl"))
        shutil.copy(first, first.with_name("table-6-20261211T060000Z.jsonl"))
        with self.assertRaisesRegex(ValueError, "not the same set"):
            guest_evidence.build(tmp / "evidence/counted-3", tmp)

    def test_refuses_a_run_whose_events_differ_from_its_case(self):
        tmp = self.scratch()
        log = next((tmp / "evidence/counted-3/wrap").glob("wrap-2-*.jsonl"))
        lines = log.read_bytes().split(b"\n")
        # A well-formed log with its own receipt, but with one event fewer than the other four.
        import hashlib
        from tools.verify_evidence import canonical_event
        events = [json.loads(line) for line in lines[1:-2]][:-2]
        fail = json.loads(lines[-3])
        fail["seq"] = events[-1]["seq"] + 1
        events.append(fail)
        footer = json.loads(lines[-2])
        footer["events"] = len(events)
        footer["normalized_sha256"] = hashlib.sha256(b"\n".join(map(canonical_event, events))).hexdigest()
        data = b"\n".join([lines[0], *(canonical_event(e) for e in events), canonical_event(footer), b""])
        log.write_bytes(data)
        receipts = tmp / "evidence/counted-3/runs.json"
        doc = json.loads(receipts.read_text())
        row = next(r for r in doc["runs"] if r["log"].endswith(log.name))
        row["log_sha256"] = guest_evidence.sha256(data)
        row["normalized_sha256"] = footer["normalized_sha256"]
        receipts.write_text(json.dumps(doc))
        with self.assertRaisesRegex(ValueError, "events differ from the first wrap run"):
            guest_evidence.build(tmp / "evidence/counted-3", tmp)

if __name__ == "__main__":
    unittest.main()
