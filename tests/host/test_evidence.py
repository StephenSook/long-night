import contextlib
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from host.refmodel import DAY_NS, HOUR_NS
from tools.verify_evidence import (counted_argv_problem, counted_ventd_argv, passes_window, read_run, verify_coverage,
                                   verify_prereg)

ROOT = Path(__file__).resolve().parents[2]
TABLE_NS = 4096 * HOUR_NS


def event(seq, vns, kind="read", **detail):
    return dict(type="event", seq=seq, vns=vns, member=0, tid=0, kind=kind, detail=detail)


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        self.reset_root()

    def reset_root(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def write_log(self, run_id, records, case="table", outcome="FAIL_DETECTED",
                  when=TABLE_NS, scenario_name="ward-quiet", seed=0, **footer_edits):
        header = dict(type="header", format="longnight-evidence/1", run_id=run_id,
                      case=case, scenario=scenario_name, seed=seed, code_sha="0" * 40,
                      guest_uname="fixture", qemu_cmd=["qemu-system-x86_64", "-nographic"],
                      prereg_sha="a" * 40, started_utc="2026-12-10T18:00:00Z")
        body = "\n".join(json.dumps(e, sort_keys=True, separators=(",", ":")) for e in records)
        footer = dict(type="result", outcome=outcome, failure_vns=when, events=len(records),
                      normalized_sha256=hashlib.sha256(body.encode("ascii")).hexdigest())
        footer.update(footer_edits)
        log = self.root / f"{run_id}.jsonl"
        log.write_text("\n".join(json.dumps(r) for r in [header, *records, footer]) + "\n",
                       encoding="utf-8")
        return log

    def cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "tools/verify_evidence.py"), *args],
                              capture_output=True, text=True)

    def test_good_repeated_set_ignores_header_run_id_and_spacing(self):
        records = [event(0, 0, note="\u00f1"), event(2, TABLE_NS, "fail", reason="table")]
        logs = [self.write_log(f"run-{i}", records) for i in range(5)]
        result = self.cli("--counted", "--no-receipts", *logs)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("table 5/5 in window; hashes identical: PASS", result.stdout)
        self.assertIn("receipts: NOT CHECKED", result.stdout)
        self.assertEqual(self.cli(logs[0]).returncode, 0)
        self.assertEqual(self.cli("--counted", "--no-receipts", logs[0]).returncode, 1)
        self.assertEqual(self.cli("--counted", *logs).returncode, 2)
        self.assertEqual(self.cli(*logs[:4]).returncode, 1)

    def test_counted_runs_accept_events_from_member_zero_only(self):
        fail = event(2, TABLE_NS, "fail", reason="table")
        logs = [self.write_log(f"run-{i}", [event(0, 0), fail]) for i in range(5)]
        self.assertEqual(self.cli("--counted", "--no-receipts", *logs).returncode, 0)
        intruder = dict(fail, member=1)
        logs[2] = self.write_log("run-2", [event(0, 0), intruder])
        result = self.cli("--counted", "--no-receipts", *logs)
        self.assertEqual(result.returncode, 1)
        self.assertIn("events from member slots [1]", result.stdout)

    def test_counted_runs_reject_member_events_from_a_second_thread(self):
        fail = event(2, TABLE_NS, "fail", reason="table")
        logs = [self.write_log(f"run-{i}", [event(0, 0), fail]) for i in range(5)]
        logs[3] = self.write_log("run-3", [event(0, 0, step=1), event(1, 0, step=2) | {"tid": 1}, fail])
        self.assertEqual(self.cli(logs[3]).returncode, 0)  # a plain check allows threads
        result = self.cli("--counted", "--no-receipts", *logs)
        self.assertEqual(result.returncode, 1)
        self.assertIn("member events from thread indexes [1]", result.stdout)

    def receipts_for(self, logs, drop=(), receipt_format="longnight-receipt/3", **edits):
        runs = []
        for log in logs:
            run, data = read_run(log), log.read_bytes()
            header = json.loads(data.split(b"\n", 1)[0])
            record = dict(log=str(log), run_id=header["run_id"], case=header["case"],
                          code_sha=header["code_sha"], guest_uname=header["guest_uname"],
                          log_sha256=hashlib.sha256(data).hexdigest(), outcome=run.outcome,
                          normalized_sha256=run.digest, failure_vns=run.failure_vns, warpd_exit=0,
                          ventd_exit=0 if header["case"] in ("none", "fixed") else 3,
                          runner_verdict="COUNTED", period_ms=60000,
                          qemu_cmd_sha256=hashlib.sha256(json.dumps(header["qemu_cmd"], separators=(",", ":"))
                                                         .encode()).hexdigest(),
                          binary_sha256={name: "b" * 64 for name in ("warpd", "warp-run", "libwarp.so", "ventd")},
                          ventd_argv=counted_ventd_argv(run.case), guest_rc=0,
                          warpd_argv=["--runmask", "8", "--admit-only", "4242", "--exit-when-empty"],
                          warp_run_argv=["--lib", f"/tmp/ln/batch-{'0' * 12}-{'a' * 12}/libwarp.so", "--member", "0",
                                         "--events", "--one-thread"],
                          warpd_selftest="passed")
            record.update(edits)
            for key in drop:
                record.pop(key)
            runs.append(record)
        path = self.root / "runs.json"
        path.write_text(json.dumps({"format": receipt_format, "runs": runs}))
        return path

    def test_counted_logs_need_matching_runner_receipts(self):
        fail = event(2, TABLE_NS, "fail", reason="table")
        logs = [self.write_log(f"run-{i}", [event(0, 0), fail]) for i in range(5)]
        runs = self.receipts_for(logs)
        result = self.cli("--counted", "--runs", runs, *logs)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # A header edit leaves the event digest valid; only the receipt sees it.
        text = logs[1].read_text()
        logs[1].write_text(text.replace('"run_id": "run-1"', '"run_id": "run-9"'))
        self.assertEqual(read_run(logs[1]).run_id, "run-9")
        result = self.cli("--counted", "--runs", runs, *logs)
        self.assertEqual(result.returncode, 1)
        self.assertIn("log bytes differ from the runner receipt", result.stdout)
        logs[1].write_text(text)
        for edits, message in [({"code_sha": "1" * 40}, "receipt code_sha differs"),
                               ({"failure_vns": 42}, "receipt failure_vns differs"),
                               ({"outcome": "NO_FAILURE"}, "receipt outcome or digest differs"),
                               ({"ventd_exit": 0}, "VOID by exit status: warpd 0 (want 0), ventd 0 (want 3)"),
                               ({"ventd_exit": None}, "ventd None (want 3)"),
                               ({"warpd_exit": 1}, "warpd 1 (want 0)"),
                               ({"period_ms": 10}, "period_ms 10 is not the counted 60000"),
                               ({"runner_verdict": "VOID", "runner_note": "timed out"},
                                "runner verdict 'VOID': timed out")]:
            with self.subTest(message=message):
                result = self.cli("--counted", "--runs", self.receipts_for(logs, **edits), *logs)
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stdout)
        other = self.write_log("run-x", [event(0, 0), fail])
        result = self.cli("--counted", "--runs", runs, *logs[:4], other)
        self.assertIn("no runner receipt names this log", result.stdout)

    def test_counted_cases_must_share_the_ventd_executable(self):
        manifest = json.loads((ROOT / "evidence/counted-3/runs.json").read_text())
        for row in manifest["runs"]:
            if row["case"] == "wrap":
                row["binary_sha256"]["ventd"] = "c" * 64
        runs = self.root / "runs.json"
        runs.write_text(json.dumps(manifest))
        logs = [ROOT / row["log"] for row in manifest["runs"]]
        result = self.cli("--counted", "--runs", runs, *logs)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("different ventd", result.stdout)

    def test_receipts_need_binary_hashes_and_one_build_and_guest_per_case(self):
        fail = event(2, TABLE_NS, "fail", reason="table")
        logs = [self.write_log(f"run-{i}", [event(0, 0), fail]) for i in range(5)]
        result = self.cli("--counted", "--runs", self.receipts_for(logs, drop=("binary_sha256",)), *logs)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("receipt binary_sha256 must hash warp-run, warpd, libwarp.so, ventd", result.stdout)
        runs = self.receipts_for(logs)
        data = json.loads(runs.read_text())
        data["runs"][3]["binary_sha256"]["warpd"] = "c" * 64
        runs.write_text(json.dumps(data))
        result = self.cli("--counted", "--runs", runs, *logs)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("table: FAIL (the runs differ in binary_sha256)", result.stdout)
        # A header and receipt that agree with each other but name another
        # revision still split the case.
        logs[2].write_text(logs[2].read_text().replace('"code_sha": "' + "0" * 40, '"code_sha": "' + "1" * 40))
        runs = self.receipts_for(logs)
        data = json.loads(runs.read_text())
        data["runs"][2]["warp_run_argv"][1] = f"/tmp/ln/batch-{'1' * 12}-{'a' * 12}/libwarp.so"  # its own batch
        runs.write_text(json.dumps(data))
        result = self.cli("--counted", "--runs", runs, *logs)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("table: FAIL (the runs differ in code_sha)", result.stdout)
        logs[2].write_text(logs[2].read_text().replace('"qemu-system-x86_64"', '"qemu-system-x86_64", "-s"'))
        result = self.cli("--counted", "--runs", self.receipts_for(logs, qemu_cmd_sha256="d" * 64), *logs)
        self.assertIn("receipt qemu_cmd_sha256 differs from the log header", result.stdout)

    def test_receipt_ventd_argv_must_be_the_run_definition(self):
        fail = event(2, TABLE_NS, "fail", reason="table")
        logs = [self.write_log(f"run-{i}", [event(0, 0), fail]) for i in range(5)]
        base = ["--defect", "table", "--period-ms", "60000"]
        for argv in (base + ["--period-ms", "120000"], base + ["--defect", "none"],
                     ["--defect", "wrap", "--period-ms", "60000"], base + ["--days", "300"], None):
            with self.subTest(argv=argv):
                result = self.cli("--counted", "--runs", self.receipts_for(logs, ventd_argv=argv), *logs)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("differs from scenarios/runs/counted.json", result.stdout)
        good = self.cli("--counted", "--runs", self.receipts_for(logs, ventd_argv=base), *logs)
        self.assertEqual(good.returncode, 0, good.stdout)

    def test_run_definition_cannot_override_the_period_or_defect(self):
        self.assertEqual(counted_ventd_argv("table"), ["--defect", "table", "--period-ms", "60000"])
        rundef = json.loads((ROOT / "scenarios/runs/counted.json").read_text())
        for extra in (["--period-ms", "120000"], ["--defect", "none"]):
            rundef["cases"]["table"]["ventd_args"] = extra
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, "must not set"):
                counted_ventd_argv("table", rundef)
        rundef["cases"]["table"]["ventd_args"] = []
        rundef["profile"]["period_ms"] = 120000
        with self.assertRaisesRegex(ValueError, "is not 60000"):
            counted_ventd_argv("table", rundef)

    def test_runner_counts_only_a_clean_run_and_never_a_smoke_run(self):
        from engine.run_counted import runner_verdict
        batch = "/tmp/ln/batch-aaaa-01"
        log = f"{batch}/table-1.jsonl"
        status = f"run1-status {log} ventd=3 warpd=0\n"
        launch = (f"run1-launch warp-run --lib {batch}/libwarp.so --member 0 --events --one-thread\n"
                  f"run1-launch warpd --runmask 8 --admit-only 4242 --exit-when-empty\n"
                  "warpd: reader self-test passed (park on warpd, condvar, condvar with a timeout)\n")
        ok = f"run1-hashes {batch} ok\n" + launch + status
        one = dict(members={0}, member_tids={0})
        self.assertEqual(runner_verdict("table", log, ok, 0, "FAIL_DETECTED", 0, **one)["runner_verdict"], "COUNTED")
        for members, tids, why in [({0, 1}, {0}, "member slots [0, 1]"), ({1}, {0}, "member slots [1]"),
                                   ({0}, {0, 1}, "member thread indexes [0, 1]")]:
            with self.subTest(why=why):
                verdict = runner_verdict("table", log, ok, 0, "FAIL_DETECTED", 0, members=members, member_tids=tids)
                self.assertEqual(verdict["runner_verdict"], "VOID")
                self.assertIn(why, verdict["runner_note"])
        for args, why in [((status, 0, "FAIL_DETECTED", 0), "0 binary re-hash lines for " + batch),
                          (("run1-hashes /tmp/ln ok\n" + status, 0, "FAIL_DETECTED", 0), "0 binary re-hash lines"),
                          (("run1: libwarp.so hash x differs\n", 3, "VOID", 0), "0 binary re-hash lines"),
                          ((ok, 0, "VOID", 0), "the log is VOID"),
                          ((ok, 1, "FAIL_DETECTED", 0), "guest command exit 1"),
                          ((ok, 0, "FAIL_DETECTED", 1), "the log does not verify"),
                          ((ok + status.replace("warpd=0", "warpd=1"), 0, "FAIL_DETECTED", 0), "2 status lines"),
                          (("ventd exit 3\nwarpd exit 0\n", 0, "FAIL_DETECTED", 0), "0 status lines"),
                          ((f"run1-hashes {batch} ok\nrun1-status /tmp/ln/other.jsonl ventd=3 warpd=0\n", 0,
                            "FAIL_DETECTED", 0),
                           "0 status lines")]:
            with self.subTest(why=why):
                verdict = runner_verdict("table", log, *args, **one)
                self.assertEqual(verdict["runner_verdict"], "VOID")
                self.assertIn(why, verdict["runner_note"])
        self.assertEqual(runner_verdict("table", log, ok, 0, "FAIL_DETECTED", 0, smoke=True, **one)["runner_verdict"],
                         "SMOKE")

    def test_runner_needs_the_launch_guards_and_the_reader_self_test(self):
        from engine.run_counted import runner_verdict
        batch = "/tmp/ln/batch-aaaa-01"
        log = f"{batch}/table-1.jsonl"
        tail = f"run1-status {log} ventd=3 warpd=0\n"
        wr = f"run1-launch warp-run --lib {batch}/libwarp.so --member 0 --events --one-thread\n"
        wd = "run1-launch warpd --runmask 8 --admit-only 4242 --exit-when-empty\n"
        st = "warpd: reader self-test passed (park on warpd, condvar, condvar with a timeout)\n"
        head = f"run1-hashes {batch} ok\n"
        one = dict(members={0}, member_tids={0})
        good = runner_verdict("table", log, head + wr + wd + st + tail, 0, "FAIL_DETECTED", 0, **one)
        self.assertEqual(good["runner_verdict"], "COUNTED", good["runner_note"])
        self.assertEqual(good["warpd_argv"], ["--runmask", "8", "--admit-only", "4242", "--exit-when-empty"])
        self.assertEqual(good["warp_run_argv"][-1], "--one-thread")
        self.assertEqual(good["warpd_selftest"], "passed")
        for stdout, why in [(head + wr + wd + tail, "reader self-test"),
                            (head + wr + wd.replace(" --admit-only 4242", "") + st + tail, "--admit-only"),
                            (head + wr.replace(" --one-thread", "") + wd + st + tail, "--one-thread"),
                            (head + wd + st + tail, "warp-run launch lines"),
                            (head + wr + wd + wd + st + tail, "warpd launch lines")]:
            with self.subTest(why=why):
                verdict = runner_verdict("table", log, stdout, 0, "FAIL_DETECTED", 0, **one)
                self.assertEqual(verdict["runner_verdict"], "VOID")
                self.assertIn(why, verdict["runner_note"])

    def test_counted_receipts_need_the_launch_record(self):
        fail = event(2, TABLE_NS, "fail", reason="table")
        logs = [self.write_log(f"run-{i}", [event(0, 0), fail]) for i in range(5)]
        good = self.cli("--counted", "--runs", self.receipts_for(logs), *logs)
        self.assertEqual(good.returncode, 0, good.stdout)
        good_wd = ["--runmask", "8", "--admit-only", "4242", "--exit-when-empty"]
        good_wr = ["--lib", f"/tmp/ln/batch-{'0' * 12}-{'a' * 12}/libwarp.so", "--member", "0", "--events",
                   "--one-thread"]
        for edits, why in [(dict(warpd_argv=["--runmask", "8", "--exit-when-empty"]), "warpd"),
                           (dict(warp_run_argv=["--member", "0", "--events"]), "warp-run"),
                           (dict(warpd_selftest="missing"), "reader self-test"),
                           # extra flags that would defeat the checks the receipt claims
                           (dict(warpd_argv=good_wd + ["--no-quiescence-check", "--runmask", "1"]), "warpd"),
                           (dict(warpd_argv=["--runmask", "8", "--runmask", "1", "--admit-only", "4242",
                                             "--exit-when-empty"]), "warpd"),
                           (dict(warp_run_argv=good_wr[:-1] + ["--", "--one-thread"]), "warp-run"),
                           (dict(warp_run_argv=good_wr + ["--allow-threads"]), "warp-run"),
                           # the library must be the one in the hashed batch of this commit
                           (dict(warp_run_argv=["--lib", "/tmp/alternate/libwarp.so"] + good_wr[2:]), "batch"),
                           (dict(warp_run_argv=["--lib", f"/tmp/ln/batch-{'1' * 12}-{'a' * 12}/libwarp.so"]
                                 + good_wr[2:]), "batch"),
                           (dict(warpd_argv=["--runmask", "8", "--admit-only", "2147483648", "--exit-when-empty"]),
                            "warpd"),
                           (dict(warpd_argv=["--runmask", "8", "--admit-only", "\u00b2", "--exit-when-empty"]),
                            "warpd")]:
            with self.subTest(why=why):
                result = self.cli("--counted", "--runs", self.receipts_for(logs, **edits), *logs)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(why, result.stdout)

    def test_format_2_receipts_are_refused_even_with_guest_rc_zero(self):
        fail = event(2, TABLE_NS, "fail", reason="table")
        logs = [self.write_log(f"run-{i}", [event(0, 0), fail]) for i in range(5)]
        old = self.receipts_for(logs, receipt_format="longnight-receipt/2")
        self.assertEqual(json.loads(old.read_text())["format"], "longnight-receipt/2")
        result = self.cli("--counted", "--runs", old, *logs)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("no launch record", result.stdout)

    def test_counted_binaries_need_a_clean_build_record_at_the_pinned_commit(self):
        from engine.run_counted import BINARIES, build_record_problem
        sha = "a" * 40
        hashes = {name: name[0] * 64 for name in BINARIES}
        record = {"source_sha": sha, "sources_dirty": False,
                  "artifacts": {rel: hashes[name] for name, rel in BINARIES.items()}}
        self.assertIsNone(build_record_problem(record, sha, hashes))
        for broken, why in [(None, "no build-qnx/build-record.json"),
                            (dict(record, source_sha="b" * 40), "were built from " + "b" * 40),
                            (dict(record, sources_dirty=True), "uncommitted changes"),
                            (dict(record, artifacts={}), "differs from the file the build recorded")]:
            with self.subTest(why=why):
                self.assertIn(why, build_record_problem(broken, sha, hashes))

    def test_format_3_receipts_need_guest_rc_zero(self):
        fail = event(2, TABLE_NS, "fail", reason="table")
        logs = [self.write_log(f"run-{i}", [event(0, 0), fail]) for i in range(5)]
        self.assertEqual(json.loads(self.receipts_for(logs).read_text())["format"], "longnight-receipt/3")
        for edits in ({"guest_rc": 1}, {"guest_rc": False}, {"runner_verdict": "SMOKE"}):
            with self.subTest(edits=edits):
                result = self.cli("--counted", "--runs", self.receipts_for(logs, **edits), *logs)
                self.assertEqual(result.returncode, 1, result.stdout)

    def test_format_1_is_refused_outside_the_pinned_counted_2_set(self):
        fail = event(2, TABLE_NS, "fail", reason="table")
        logs = [self.write_log(f"run-{i}", [event(0, 0), fail]) for i in range(5)]
        bad = self.receipts_for(logs, guest_rc=1, ventd_argv=["--defect", "table", "--period-ms", "120000"])
        self.assertEqual(self.cli("--counted", "--runs", bad, *logs).returncode, 1)
        bad.write_text(bad.read_text().replace("longnight-receipt/3", "longnight-receipt/1"))
        result = self.cli("--counted", "--runs", bad, *logs)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("format 1 receipts are accepted only for the pinned", result.stdout)

    def test_the_pinned_counted_2_set_still_verifies_as_format_1(self):
        for case in ("table", "wrap", "none"):
            logs = sorted((ROOT / "evidence/counted-2" / case).glob("*.jsonl"))
            result = self.cli("--counted", "--runs", ROOT / "evidence/counted-2/runs.json", *logs)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("ventd_argv is not checked", result.stdout)

    def test_a_counted_run_definition_may_not_add_a_non_counted_ventd_option(self):
        # The breath page writes no events, so matching hashes could never show it
        # was off: a counted run must refuse it, and every other non-counted option.
        rundef = json.loads((ROOT / "scenarios/runs/counted.json").read_text())
        for extra in (["--breath-shm", "/ln-review-test"], ["--seed", "5"], ["--days"], ["--days", "x"],
                      ["--days", "3652", "--days", "10"], ["--period-ms", "10"], ["--days", "281474976714308"],
                      ["--days", "36526"]):
            with self.subTest(extra=extra):
                bad = json.loads(json.dumps(rundef))
                bad["cases"]["none"]["ventd_args"] = extra
                with self.assertRaises(ValueError):
                    counted_ventd_argv("none", bad)
        self.assertEqual(counted_ventd_argv("none", rundef), ["--defect", "none", "--period-ms", "60000", "--days", "3652"])

    def test_a_receipt_whose_ventd_argv_has_a_non_counted_option_is_refused(self):
        argv = ["--defect", "table", "--period-ms", "60000", "--breath-shm", "/ln-breath-aged"]
        self.assertIn("not a counted ventd option", counted_argv_problem(argv))
        self.assertIsNone(counted_argv_problem(["--defect", "none", "--period-ms", "60000", "--days", "3652"]))

    def test_a_ward_seeded_run_must_log_the_model_events_for_its_seed(self):
        # A ward-seeded run fails on a day that depends on its seed, so the
        # table window does not apply; instead its events must be exactly the
        # host model's for the seed in its header.
        from host.refmodel import events as model_events
        records = list(model_events("ward-seeded", 20000))
        when = records[-1]["vns"]
        good = self.write_log("ward-ok", records, when=when, scenario_name="ward-seeded", seed=20000)
        self.assertTrue(passes_window(read_run(good)))
        wrong_seed = self.write_log("ward-seed", records, when=when, scenario_name="ward-seeded", seed=20001)
        self.assertFalse(passes_window(read_run(wrong_seed)))
        changed = [dict(r) for r in records]
        changed[3] = dict(changed[3], detail={**changed[3]["detail"], "id": 999999})
        edited = self.write_log("ward-edit", changed, when=when, scenario_name="ward-seeded", seed=20000)
        self.assertFalse(passes_window(read_run(edited)))
        # The quiet table case keeps its fixed window.
        self.assertFalse(passes_window(read_run(self.write_log("quiet", records, when=when))))

    def test_ventd_with_the_breath_page_logs_what_counted_2_logged(self):
        # From 36ec565 ventd can write a breath page (--breath-shm, off by
        # default). Run with the counted arguments, the new file must log the
        # same events: the same normalized hash as every counted-2 run.
        check = sorted((ROOT / "evidence/ventd-breath-check").glob("*.jsonl"))
        self.assertEqual(len(check), 4)
        for path in check:
            run = read_run(path)
            pinned = {read_run(log).digest for log in (ROOT / "evidence/counted-2" / run.case).glob("*.jsonl")}
            self.assertEqual(len(pinned), 1)
            self.assertEqual({run.digest}, pinned, path.name)
            self.assertEqual(run.outcome, "FAIL_DETECTED")
        headers = [json.loads(path.read_text().splitlines()[0]) for path in check]
        # One table and one wrap run with each ventd: the first breath page
        # (da3c343) and breath page v2 (780a052).
        self.assertEqual(sorted((h["code_sha"][:7], h["case"]) for h in headers),
                         [("780a052", "table"), ("780a052", "wrap"), ("da3c343", "table"), ("da3c343", "wrap")])

    def verdict_matches_exit(self, result):
        last = result.stdout.strip().splitlines()[-1]
        self.assertEqual(last, "verdict: PASS" if result.returncode == 0 else "verdict: FAIL", result.stdout)

    def test_an_omitted_void_attempt_fails_its_case_line_too(self):
        fail = event(2, TABLE_NS, "fail", reason="table")
        logs = [self.write_log(f"run-{i}", [event(0, 0), fail]) for i in range(5)]
        void = self.write_log("run-void", [event(0, 0)], when=None, outcome="VOID")
        result = self.cli("--counted", "--runs", self.receipts_for([*logs, void]), *logs)
        self.assertEqual(result.returncode, 1, result.stdout)
        table = [line for line in result.stdout.splitlines() if line.startswith("table ")]
        self.assertEqual(len(table), 1, result.stdout)
        self.assertTrue(table[0].endswith("1 recorded but not given: FAIL"), table[0])
        self.verdict_matches_exit(result)

    def test_relabelling_an_omitted_receipt_case_does_not_hide_it(self):
        fail = event(2, TABLE_NS, "fail", reason="table")
        logs = [self.write_log(f"run-{i}", [event(0, 0), fail]) for i in range(5)]
        void = self.write_log("run-void", [event(0, 0)], when=None, outcome="VOID")
        runs = self.receipts_for([*logs, void])
        data = json.loads(runs.read_text())
        data["runs"][-1]["case"] = "wrap"
        runs.write_text(json.dumps(data))
        result = self.cli("--counted", "--runs", runs, *logs)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("receipt case 'wrap' differs from the log header case 'table'", result.stdout)
        self.assertNotIn(": PASS", result.stdout)
        self.verdict_matches_exit(result)

    def test_a_rejected_log_fails_its_case_line(self):
        fail = event(2, TABLE_NS, "fail", reason="table")
        logs = [self.write_log(f"run-{i}", [event(0, 0), fail]) for i in range(6)]
        logs[5] = self.write_log("run-5", [event(0, 0), dict(fail, member=1)])
        result = self.cli("--counted", "--no-receipts", *logs)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("1 rejected: FAIL", result.stdout)
        self.verdict_matches_exit(result)

    def test_every_recorded_attempt_of_a_case_must_be_given(self):
        fail = event(2, TABLE_NS, "fail", reason="table")
        logs = [self.write_log(f"run-{i}", [event(0, 0), fail]) for i in range(5)]
        void = self.write_log("run-void", [event(0, 0)], when=None, outcome="VOID")
        runs = self.receipts_for([*logs, void])
        result = self.cli("--counted", "--runs", runs, *logs)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("run-void.jsonl: FAIL (recorded in the receipts but not given)", result.stdout)
        void.unlink()
        result = self.cli("--counted", "--runs", runs, *logs)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("run-void.jsonl: FAIL (recorded in the receipts but not given)", result.stdout)

    def test_receipt_exit_statuses_use_the_normalized_case_and_must_be_integers(self):
        horizon = 3652 * DAY_NS
        logs = [self.write_log(f"fixed-{i}", [event(0, horizon)], case="fixed", outcome="NO_FAILURE",
                               when=None) for i in range(5)]
        good = self.cli("--counted", "--runs", self.receipts_for(logs), *logs)
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        for kwargs, message in [({"drop": ("ventd_exit",)}, "ventd None (want 0)"),
                                ({"drop": ("failure_vns",)}, "receipt failure_vns differs"),
                                ({"failure_vns": 42}, "receipt failure_vns differs"),
                                ({"ventd_exit": False}, "ventd False (want 0)"),
                                ({"warpd_exit": False}, "warpd False (want 0)")]:
            with self.subTest(message=message):
                result = self.cli("--counted", "--runs", self.receipts_for(logs, **kwargs), *logs)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(message, result.stdout)

    def test_flipped_byte_fails_hash(self):
        log = self.write_log("flip", [event(0, TABLE_NS, "fail", reason="table")])
        before = log.read_bytes()
        after = before.replace(b'"reason": "table"', b'"reason": "fable"')
        self.assertEqual(len(before), len(after))
        self.assertEqual(sum(a != b for a, b in zip(before, after)), 1)
        log.write_bytes(after)
        result = self.cli(log)
        self.assertEqual(result.returncode, 1)
        self.assertIn("normalized_sha256 mismatch", result.stdout)

    def test_table_run_outside_window_fails_with_valid_hash(self):
        late = 4097 * HOUR_NS
        log = self.write_log("late", [event(0, late, "fail", reason="table")], when=late)
        self.assertEqual(read_run(log).failure_vns, late)
        result = self.cli(log)
        self.assertEqual(result.returncode, 1)
        self.assertIn("0/1 in window", result.stdout)

    def test_window_endpoints_are_inclusive_without_rounding(self):
        for milli_day, extra, passes in [(170666, -1, False), (170666, 0, True),
                                         (170667, 0, True), (170667, 1, False),
                                         (248551, 0, True), (248552, 0, True)]:
            case = "table" if milli_day < 200000 else "wrap"
            with self.subTest(case=case, edge=milli_day, extra=extra):
                when = milli_day * (DAY_NS // 1000) + extra
                log = self.write_log("edge", [event(0, when, "fail", reason=case)],
                                     case=case, when=when)
                self.assertEqual(passes_window(read_run(log)), passes)

    def test_fixed_must_reach_the_horizon_and_cannot_fail_early(self):
        horizon = 3652 * DAY_NS
        for last, kind, passes in [(horizon, "read", True), (horizon - 1, "read", False),
                                    (horizon - 1, "fail", False)]:
            with self.subTest(last=last, kind=kind):
                record = event(0, last, kind, reason="fixture")
                failed = kind == "fail"
                log = self.write_log("fixed", [record], case="fixed",
                                     outcome="FAIL_DETECTED" if failed else "NO_FAILURE",
                                     when=last if failed else None)
                self.assertEqual(passes_window(read_run(log)), passes)

    def test_void_is_reported_and_never_passes(self):
        log = self.write_log("void", [], when=None, outcome="VOID")
        result = self.cli(log)
        self.assertEqual(result.returncode, 1)
        self.assertIn("1 VOID", result.stdout)

    def test_same_windows_different_digests_fail_determinism(self):
        logs = [self.write_log(f"run-{i}", [event(0, TABLE_NS, "fail", reason=str(i))])
                for i in range(5)]
        result = self.cli(*logs)
        self.assertEqual(result.returncode, 1)
        self.assertIn("table 5/5 in window; hashes differ: FAIL", result.stdout)

    def test_repeated_file_cannot_count_as_five_runs(self):
        log = self.write_log("same", [event(0, TABLE_NS, "fail", reason="table")])
        result = self.cli(*([log] * 5))
        self.assertEqual(result.returncode, 1)
        self.assertIn("duplicate run_id", result.stdout)

    def test_bad_sequence_time_schema_and_count(self):
        fail = event(2, TABLE_NS, "fail", reason="table")
        for records, edits, message in [
            ([event(2, 0), fail], {}, "seq must strictly increase"),
            ([event(0, TABLE_NS + 1), fail], {}, "vns must be non-decreasing"),
            ([event(True, 0), fail], {}, "seq must be a nonnegative integer"),
            ([dict(event(0, 0), started_utc="extra"), fail], {}, "invalid event fields"),
            ([event(0, 0, "table_used", used=5, capacity=4), fail], {}, "table_used"),
            ([fail], {"events": 2}, "event count mismatch"),
            ([fail], {"failure_vns": TABLE_NS - 1}, "must match first fail"),
            ([dict(event(0, 0, "void"), member=0xFFFFFFFF), fail], {}, "void event requires"),
            ([event(0, 0, "void"), fail], {}, "reserved kind and warpd member slot"),
            ([event(0, 0, "uncovered", state="SEM"), fail], {}, "reserved kind and warpd member slot"),
            ([dict(event(0, 0, "fail", reason="x"), member=0xFFFFFFFF)], {}, "reserved kind and warpd"),
            ([event(0, 0, note="\ud800"), fail], {}, "lone surrogate"),
            ([dict(event(0, 0, "uncovered", state="SEM"), member=0xFFFFFFFF)],
             {"outcome": "NO_FAILURE", "when": None}, "uncovered wait requires a VOID"),
            ([dict(event(0, 0, "uncovered", state="SEM"), member=0xFFFFFFFF), fail], {},
             "uncovered wait requires a VOID"),
        ]:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                read_run(self.write_log("invalid", records, **edits))

    def test_duplicate_keys_and_trailing_records_are_rejected(self):
        record = event(0, TABLE_NS, "fail", reason="table")
        log = self.write_log("extra", [record])
        log.write_text(log.read_text().replace('"seq": 0', '"seq": 0, "seq": 0'))
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            read_run(log)
        log = self.write_log("extra", [record])
        with log.open("a") as stream:
            stream.write("{}\n")
        with self.assertRaisesRegex(ValueError, "data after result"):
            read_run(log)

    def git(self, *args):
        cmd = ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
               "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args]
        return subprocess.run(cmd, cwd=self.root, capture_output=True, text=True, check=True).stdout

    def add_commit(self, relative, contents):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents)
        self.git("add", "--", relative)
        self.git("commit", "-qm", "fixture")

    def test_prereg_checks_git_history(self):
        self.git("init", "-q")
        self.add_commit("docs/PREREG.md", "rules")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(verify_prereg(self.root))
            self.add_commit("evidence/fixture.jsonl", "fixture")
            self.assertTrue(verify_prereg(self.root))
        self.add_commit("docs/PREREG.md", "edited after evidence")
        with self.assertRaisesRegex(ValueError, "changes or removes"):
            verify_prereg(self.root)

    def test_a_dated_section_may_be_appended_after_evidence(self):
        # The rules stated before the runs stay as they were; a later change is
        # recorded by appending a dated section, never by editing a line.
        self.git("init", "-q")
        self.add_commit("docs/PREREG.md", "rule one\nrule two\n")
        self.add_commit("evidence/fixture.jsonl", "fixture")
        self.add_commit("docs/PREREG.md", "rule one\nrule two\n\n## 2026-12-11: a recorded change\nwhat changed\n")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(verify_prereg(self.root))
        self.add_commit("docs/PREREG.md", "rule one\nrule 2\n\n## 2026-12-11: a recorded change\nwhat changed\n")
        with self.assertRaisesRegex(ValueError, "changes or removes"):
            verify_prereg(self.root)

    def test_an_inserted_paragraph_above_a_rule_is_refused(self):
        # Inserting text deletes no line, but the old rules are no longer a
        # prefix of the file: the change is not an append.
        self.git("init", "-q")
        self.add_commit("docs/PREREG.md", "rule one\nrule two\n")
        self.add_commit("evidence/fixture.jsonl", "fixture")
        self.add_commit("docs/PREREG.md", "rule one\nan undated exception\nrule two\n")
        with self.assertRaisesRegex(ValueError, "changes or removes"):
            verify_prereg(self.root)

    def test_a_rule_changed_in_a_merge_is_refused(self):
        self.git("init", "-q", "-b", "main")
        self.add_commit("docs/PREREG.md", "rule one\n")
        self.add_commit("evidence/fixture.jsonl", "fixture")
        self.git("checkout", "-q", "-b", "side")
        self.add_commit("other.txt", "side work")
        self.git("checkout", "-q", "main")
        self.add_commit("main.txt", "main work")
        self.git("merge", "-q", "--no-commit", "side")
        (self.root / "docs/PREREG.md").write_text("rule 1\n")
        self.git("add", "--", "docs/PREREG.md")
        self.git("commit", "-qm", "merge, rule rewritten")
        with self.assertRaisesRegex(ValueError, "changes or removes"):
            verify_prereg(self.root)

    def parallel_sections(self, merged):
        """Two branches each append a dated section; the merge commit writes `merged`."""
        self.git("init", "-q", "-b", "main")
        self.add_commit("docs/PREREG.md", "rule one\n")
        self.add_commit("evidence/fixture.jsonl", "fixture")
        self.git("checkout", "-q", "-b", "side")
        self.add_commit("docs/PREREG.md", "rule one\n## B\nb\n")
        self.git("checkout", "-q", "main")
        self.add_commit("docs/PREREG.md", "rule one\n## A\na\n")
        try:  # both sides appended at the same place: git reports a conflict
            self.git("merge", "-q", "--no-commit", "side")
        except subprocess.CalledProcessError:
            pass
        (self.root / "docs/PREREG.md").write_text(merged)
        self.git("add", "--", "docs/PREREG.md")
        self.git("commit", "-qm", "merge both sections")

    def test_a_merge_may_keep_both_parallel_sections_whole(self):
        for merged in ("rule one\n## A\na\n## B\nb\n", "rule one\n## B\nb\n## A\na\n"):
            with self.subTest(merged=merged), tempfile.TemporaryDirectory() as d:
                self.root = Path(d)
                self.parallel_sections(merged)
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertTrue(verify_prereg(self.root))

    def test_a_merge_that_edits_or_interleaves_parallel_sections_is_refused(self):
        for merged in ("rule one\n## A\na\n## B\nbb\n", "rule one\n## A\n## B\na\nb\n",
                       "rule one\n## A\na\n", "rule 1\n## A\na\n## B\nb\n"):
            with self.subTest(merged=merged), tempfile.TemporaryDirectory() as d:
                self.root = Path(d)
                self.parallel_sections(merged)
                with self.assertRaisesRegex(ValueError, "changes or removes"):
                    verify_prereg(self.root)

    def _parallel_sections(self):
        # Two branches each append their own dated section to the same rules.
        self.git("init", "-q", "-b", "main")
        self.add_commit("docs/PREREG.md", "rule one\n")
        self.add_commit("evidence/fixture.jsonl", "fixture")
        self.git("checkout", "-q", "-b", "side")
        self.add_commit("docs/PREREG.md", "rule one\n\n## 2026-12-11: side change\nside line\n")
        self.git("checkout", "-q", "main")
        self.add_commit("docs/PREREG.md", "rule one\n\n## 2026-12-11: main change\nmain line\n")
        try:
            self.git("merge", "-q", "--no-commit", "side")
        except subprocess.CalledProcessError:
            pass  # both appended to the same place: a conflict, resolved by _commit_merge

    def _commit_merge(self, contents):
        (self.root / "docs/PREREG.md").write_text(contents)
        self.git("add", "--", "docs/PREREG.md")
        self.git("commit", "-qm", "merge")

    def test_a_merge_of_two_appended_sections_passes_in_either_order(self):
        for first, second in (("main", "side"), ("side", "main")):
            with self.subTest(first=first):
                self.reset_root()
                self._parallel_sections()
                self._commit_merge(f"rule one\n\n## 2026-12-11: {first} change\n{first} line\n\n"
                                   f"## 2026-12-11: {second} change\n{second} line\n")
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertTrue(verify_prereg(self.root))

    def test_a_merge_that_drops_edits_or_adds_a_line_is_refused(self):
        cases = {
            "drops a section line": "rule one\n\n## 2026-12-11: main change\nmain line\n\n## 2026-12-11: side change\n",
            "edits a section line": ("rule one\n\n## 2026-12-11: main change\nmain line\n\n"
                                     "## 2026-12-11: side change\nside line, edited\n"),
            "adds a line": ("rule one\n\n## 2026-12-11: main change\nmain line\n\n"
                            "## 2026-12-11: side change\nside line\nan undated exception\n"),
            "splits a section": ("rule one\n\n## 2026-12-11: main change\n\n## 2026-12-11: side change\n"
                                 "side line\nmain line\n"),
            "edits a base rule": ("rule 1\n\n## 2026-12-11: main change\nmain line\n\n"
                                  "## 2026-12-11: side change\nside line\n"),
        }
        for name, contents in cases.items():
            with self.subTest(name=name):
                self.reset_root()
                self._parallel_sections()
                self._commit_merge(contents)
                with self.assertRaisesRegex(ValueError, "changes or removes"):
                    verify_prereg(self.root)

    def test_a_merge_with_an_unrelated_history_is_refused(self):
        # No shared base: a whole foreign PREREG must not pass as an appended section.
        self.git("init", "-q", "-b", "main")
        self.add_commit("docs/PREREG.md", "rule one\n")
        self.add_commit("evidence/fixture.jsonl", "fixture")
        self.git("checkout", "-q", "--orphan", "other")
        self.git("rm", "-q", "-rf", "--cached", ".")
        for stray in ("docs/PREREG.md", "evidence/fixture.jsonl"):
            (self.root / stray).unlink()
        self.add_commit("docs/PREREG.md", "a different rule\n")
        self.git("checkout", "-q", "main")
        try:
            self.git("merge", "-q", "--no-commit", "--allow-unrelated-histories", "other")
        except subprocess.CalledProcessError:
            pass
        self._commit_merge("rule one\n\na different rule\n")
        with self.assertRaisesRegex(ValueError, "changes or removes"):
            verify_prereg(self.root)

    def test_text_glued_onto_a_last_line_without_newline_is_refused(self):
        # The old bytes stay a prefix, but the last rule's line is changed.
        self.git("init", "-q")
        self.add_commit("docs/PREREG.md", "Rule remains fixed.")
        self.add_commit("evidence/fixture.jsonl", "fixture")
        self.add_commit("docs/PREREG.md", "Rule remains fixed.## 2026-12-11: A\nnew\n")
        with self.assertRaisesRegex(ValueError, "changes or removes"):
            verify_prereg(self.root)

    def test_a_merge_that_glues_a_section_onto_the_last_rule_is_refused(self):
        self.git("init", "-q", "-b", "main")
        self.add_commit("docs/PREREG.md", "Rule remains fixed.")
        self.add_commit("evidence/fixture.jsonl", "fixture")
        self.git("checkout", "-q", "-b", "side")
        self.add_commit("docs/PREREG.md", "Rule remains fixed.\n## 2026-12-11: B\nb\n")
        self.git("checkout", "-q", "main")
        self.add_commit("docs/PREREG.md", "Rule remains fixed.\n## 2026-12-11: A\na\n")
        try:
            self.git("merge", "-q", "--no-commit", "side")
        except subprocess.CalledProcessError:
            pass
        self._commit_merge("Rule remains fixed.## 2026-12-11: A\na\n## 2026-12-11: B\nb\n")
        with self.assertRaisesRegex(ValueError, "changes or removes"):
            verify_prereg(self.root)

    def test_a_merge_that_drops_a_whitespace_line_inside_a_section_is_refused(self):
        # Removing " \t" turns "Run must fail." plus "---" into a Markdown heading.
        self.git("init", "-q", "-b", "main")
        self.add_commit("docs/PREREG.md", "rule one\n")
        self.add_commit("evidence/fixture.jsonl", "fixture")
        self.git("checkout", "-q", "-b", "side")
        self.add_commit("docs/PREREG.md", "rule one\n\n## 2026-12-11: B\nRun must fail.\n \t\n---\n")
        self.git("checkout", "-q", "main")
        self.add_commit("docs/PREREG.md", "rule one\n\n## 2026-12-11: A\na\n")
        try:
            self.git("merge", "-q", "--no-commit", "side")
        except subprocess.CalledProcessError:
            pass
        self._commit_merge("rule one\n\n## 2026-12-11: A\na\n\n## 2026-12-11: B\nRun must fail.\n---\n")
        with self.assertRaisesRegex(ValueError, "changes or removes"):
            verify_prereg(self.root)

    def test_a_merge_that_drops_an_empty_line_ending_a_section_is_refused(self):
        # The empty line after </div> ends the HTML block; without it B is no heading.
        self.git("init", "-q", "-b", "main")
        self.add_commit("docs/PREREG.md", "R\n")
        self.add_commit("evidence/fixture.jsonl", "fixture")
        self.git("checkout", "-q", "-b", "side")
        self.add_commit("docs/PREREG.md", "R\n\n## 2026-12-12: B\nRule B\n")
        self.git("checkout", "-q", "main")
        self.add_commit("docs/PREREG.md", "R\n\n## 2026-12-11: A\n<div>Rule A</div>\n\n")
        try:
            self.git("merge", "-q", "--no-commit", "side")
        except subprocess.CalledProcessError:
            pass
        self._commit_merge("R\n\n## 2026-12-11: A\n<div>Rule A</div>\n## 2026-12-12: B\nRule B\n")
        with self.assertRaisesRegex(ValueError, "changes or removes"):
            verify_prereg(self.root)

    def test_a_merge_that_drops_the_final_line_ending_is_refused(self):
        self._parallel_sections()
        self._commit_merge("rule one\n\n## 2026-12-11: main change\nmain line\n\n## 2026-12-11: side change\nside line")
        with self.assertRaisesRegex(ValueError, "changes or removes"):
            verify_prereg(self.root)

    def test_an_octopus_merge_with_a_shared_section_passes(self):
        self.git("init", "-q", "-b", "main")
        self.add_commit("docs/PREREG.md", "R\n")
        self.add_commit("evidence/fixture.jsonl", "fixture")
        self.git("checkout", "-q", "-b", "shared")
        self.add_commit("docs/PREREG.md", "R\n\n## 2026-12-11: A\na\n")
        self.git("checkout", "-q", "-b", "longer")
        self.add_commit("docs/PREREG.md", "R\n\n## 2026-12-11: A\na\n\n## 2026-12-11: B\nb\n")
        self.git("checkout", "-q", "main")
        self.add_commit("other.txt", "other work")
        self.git("merge", "-q", "--no-edit", "shared", "longer")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(verify_prereg(self.root))

    def test_a_criss_cross_merge_that_keeps_both_files_passes(self):
        self.git("init", "-q", "-b", "main")
        self.add_commit("docs/PREREG.md", "R\n")
        self.add_commit("evidence/fixture.jsonl", "fixture")
        self.git("checkout", "-q", "-b", "side")
        self.add_commit("docs/PREREG.md", "R\n\n## 2026-12-11: B\nb\n")
        self.git("checkout", "-q", "main")
        self.add_commit("docs/PREREG.md", "R\n\n## 2026-12-11: A\na\n")
        main_tip = self.git("rev-parse", "HEAD").strip()
        both = "R\n\n## 2026-12-11: A\na\n\n## 2026-12-11: B\nb\n"
        try:
            self.git("merge", "-q", "--no-commit", "side")
        except subprocess.CalledProcessError:
            pass
        self._commit_merge(both)
        self.git("checkout", "-q", "side")
        try:
            self.git("merge", "-q", "--no-commit", main_tip)
        except subprocess.CalledProcessError:
            pass
        self._commit_merge(both)
        self.add_commit("docs/PREREG.md", both + "\n## 2026-12-12: C\nc\n")
        self.git("checkout", "-q", "main")
        try:
            self.git("merge", "-q", "--no-commit", "side")
        except subprocess.CalledProcessError:
            pass
        self._commit_merge(both + "\n## 2026-12-12: C\nc\n")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(verify_prereg(self.root))

    def test_prereg_rejects_evidence_in_the_same_commit(self):
        self.git("init", "-q")
        for name in ("docs/PREREG.md", "evidence/fixture.jsonl"):
            path = self.root / name
            path.parent.mkdir()
            path.write_text(name)
            self.git("add", "--", name)
        self.git("commit", "-qm", "same commit")
        with self.assertRaisesRegex(ValueError, "does not precede"):
            verify_prereg(self.root)

    def copy_coverage_row(self, wrapper="clock_gettime"):
        register = json.loads((ROOT / "docs/coverage.json").read_text())
        row = next(r for r in register["wrappers"] if r["wrapper"] == wrapper)
        folder = Path(row["green_log"]).parent  # the run the register names now
        shutil.copytree(ROOT / folder, self.root / folder)
        chains = self.root / "docs/coverage-chains.json"
        chains.parent.mkdir(parents=True, exist_ok=True)
        chains.write_bytes((ROOT / "docs/coverage-chains.json").read_bytes())
        coverage = self.root / "coverage.json"
        coverage.write_text(json.dumps(register))
        return coverage, row

    def check_coverage(self, path, root=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ok = verify_coverage(path, root or self.root)
        return ok, out.getvalue()

    def test_covered_requires_three_existing_files(self):
        coverage, row = self.copy_coverage_row()
        self.assertTrue(self.check_coverage(coverage)[0])
        for field in ("green_log", "red_mutant_log", "static_hit"):
            with self.subTest(field=field):
                missing = self.root / row[field]
                saved = missing.read_bytes()
                missing.unlink()
                self.assertFalse(self.check_coverage(coverage)[0])
                missing.write_bytes(saved)

    def test_the_committed_coverage_register_passes(self):
        ok, out = self.check_coverage(ROOT / "docs/coverage.json", ROOT)
        self.assertTrue(ok, out)
        self.assertIn("33 COVERED: PASS", out)

    def test_coverage_needs_each_name_once_and_a_reason_for_each_limit(self):
        register = json.loads((ROOT / "docs/coverage.json").read_text())
        rows = register["wrappers"]
        path = self.root / "coverage.json"
        for name, changed in (
            ("duplicate", [rows[0], rows[0], *rows[2:]]),
            ("missing", rows[:-1]),
            ("unknown", [*rows[:-1], dict(rows[-1], wrapper="other")]),
            ("no name", [{"status": "UNCOVERED"}]),
            ("no reason", [*rows[:-1], dict(rows[-1], note=" ")]),
            ("no source", [dict(rows[0], file=""), *rows[1:]]),
        ):
            with self.subTest(name):
                path.write_text(json.dumps(dict(register, wrappers=changed)))
                self.assertFalse(self.check_coverage(path, ROOT)[0])

    def test_a_register_in_another_format_is_refused(self):
        coverage, _ = self.copy_coverage_row()
        register = json.loads(coverage.read_text())
        for fmt in ("longnight-coverage/1", None):
            with self.subTest(format=fmt):
                if fmt is None:
                    register.pop("format", None)
                else:
                    register["format"] = fmt
                coverage.write_text(json.dumps(register))
                with self.assertRaisesRegex(ValueError, "format must be longnight-coverage/2"):
                    self.check_coverage(coverage)

    def test_a_row_relabelled_covered_whose_mutant_passed_fails(self):
        # The first register's usleep files: its one-wrapper mutant passed.
        row = {"wrapper": "usleep", "status": "COVERED", "file": "libwarp/warp_sleep.c",
               "green_log": "evidence/coverage/usleep-green.txt", "red_mutant_log": "evidence/coverage/usleep-red.txt",
               "static_hit": "evidence/coverage/static/usleep.txt",
               "mutant_leaves_out": json.loads((ROOT / "docs/coverage-chains.json").read_text())["chains"]["usleep"]}
        path = self.root / "coverage.json"
        path.write_text(json.dumps({"format": "longnight-coverage/2", "code_sha": "d018db646da615ef8d48ad41686621574851b69f",
                                    "wrappers": [row]}))
        ok, out = self.check_coverage(path, ROOT)
        self.assertFalse(ok, out)
        self.assertIn("(usleep): red: guest output says PASS usleep, exit 0", out)

    def test_a_row_whose_mutant_left_out_less_than_its_chain_fails(self):
        coverage, row = self.copy_coverage_row()
        register = json.loads(coverage.read_text())
        register["wrappers"][0]["mutant_leaves_out"] = [row["wrapper"]]
        coverage.write_text(json.dumps(register))
        ok, out = self.check_coverage(coverage)
        self.assertFalse(ok, out)
        self.assertIn("mutant_leaves_out is not this wrapper's chain", out)

    def test_each_coverage_file_is_checked_for_what_it_must_say(self):
        coverage, row = self.copy_coverage_row()
        green, red, static = (self.root / row[f] for f in ("green_log", "red_mutant_log", "static_hit"))
        code = json.loads(coverage.read_text())["code_sha"]
        lib_hash = next(line.rsplit("sha256 ", 1)[1].rstrip(")") for line in static.read_text().splitlines()
                        if line.startswith("libwarp.so exports clock_gettime:"))
        chain = " ".join(row["mutant_leaves_out"])
        tampers = {
            "green guest exit 124": (green, "guest exit: 0", "guest exit: 124"),
            "green second status": (green, "PASS clock_gettime\n", "PASS clock_gettime\nPASS clock_gettime\n"),
            "green no wraptest exit": (green, "wraptest exit 0\n", ""),
            "green other wrapper": (green, "wrapper: clock_gettime", "wrapper: time"),
            "green run as red": (green, "run: green (expects PASS)", "run: red (expects FAIL)"),
            "red mutant passed": (red, "wraptest exit 1", "wraptest exit 0"),
            "red ran the full library": (red, "libwarp/mutants/libwarp-no-clock_gettime.so sha256",
                                         "libwarp/libwarp.so sha256"),
            "red verdict": (red, "verdict: as expected", "verdict: NOT as expected"),
            "static no hit": (static, "static hit: yes", "static hit: no"),
            "static mutant exports": (static, "libwarp-no-clock_gettime.so exports clock_gettime: no",
                                      "libwarp-no-clock_gettime.so exports clock_gettime: yes"),
            "static other library": (static, lib_hash, "e" * 64),
            "red other code_sha": (red, f"code_sha: {code}", f"code_sha: {'e' if code[0] != 'e' else 'f'}{code[1:]}"),
            "static shorter chain": (static, f"(docs/coverage-chains.json): {chain}\n",
                                     "(docs/coverage-chains.json): clock_gettime\n"),
            "static mutant exports the chain": (static, "libwarp-no-clock_gettime.so exports none of them: yes",
                                                "libwarp-no-clock_gettime.so exports none of them: no"),
            "static library lacks the chain": (static, "libwarp.so exports all of them: yes",
                                               "libwarp.so exports all of them: no"),
        }
        for name, (path, old, new) in tampers.items():
            with self.subTest(name):
                saved = path.read_text()
                self.assertEqual(saved.count(old), 1, name)
                path.write_text(saved.replace(old, new))
                ok, out = self.check_coverage(coverage)
                self.assertFalse(ok, out)
                path.write_text(saved)
        self.assertTrue(self.check_coverage(coverage)[0])
