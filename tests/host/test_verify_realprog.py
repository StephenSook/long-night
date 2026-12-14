"""tools/verify_realprog.py: the coreMQTT runs' rules, on synthetic logs in warpd's format."""
import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from tools.verify_evidence import canonical_event
from tools.verify_realprog import DAY_NS, check_all, log_problem, read_log

ROOT = Path(__file__).resolve().parents[2]
RUNDEF = json.loads((ROOT / "realprog/runs.json").read_text())
CASES = set(RUNDEF["cases"])
FAIL_MS = 4_294_950_000  # the first PINGREQ in the bug's span (docs/PREREG.md)


def event(seq, vns, kind, detail):
    return {"type": "event", "seq": seq, "vns": vns, "member": 0, "tid": 0, "kind": kind, "detail": detail}


def write_log(path: Path, case: str, events: list, run_id: str = "r1", void: bool = False) -> None:
    header = {"type": "header", "format": "longnight-evidence/1", "run_id": run_id, "case": case,
              "scenario": "coremqtt-uptime", "seed": 0, "code_sha": "a" * 40, "guest_uname": "QNX test",
              "qemu_cmd": "qemu-system-x86_64", "prereg_sha": "b" * 40, "started_utc": "2026-12-11T00:00:00Z"}
    digest = hashlib.sha256(b"\n".join(canonical_event(e) for e in events)).hexdigest()
    fails = [e for e in events if e["kind"] == "fail"]
    outcome = "VOID" if void else "FAIL_DETECTED" if fails else "NO_FAILURE"
    footer = {"type": "result", "outcome": outcome, "failure_vns": fails[0]["vns"] if fails and not void else None,
              "events": len(events), "normalized_sha256": digest}
    lines = [json.dumps(header, sort_keys=True)] + [json.dumps(e, sort_keys=True) for e in events]
    path.write_text("\n".join(lines + [json.dumps(footer, sort_keys=True)]) + "\n")


def run_events(case: str, fail_ms: int | None = FAIL_MS, horizon: int = 100) -> list:
    evs = [event(0, 0, "connected", {"coremqtt": case[5:], "keep_alive_s": 10, "send_bytes_per_call": 1})]
    last_day = int(fail_ms * 10**6 // DAY_NS) if fail_ms is not None else horizon
    for d in range(1, last_day + 1):
        evs.append(event(len(evs), d * DAY_NS, "uptime", {"day": d, "pings": d * 8640}))
    if fail_ms is not None:
        evs.append(event(len(evs), fail_ms * 10**6, "fail", {"get_time_ms": fail_ms, "pings": fail_ms // 10000 - 1,
                                                             "reason": "MQTT_ProcessLoop failed",
                                                             "status": "MQTTSendFailed"}))
    else:
        evs.append(event(len(evs), horizon * DAY_NS, "horizon", {"days": horizon, "pings": horizon * 8640}))
    return evs


class RealProgramRulesTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)

    def problem(self, case, events, void=False):
        if void:  # warpd marks a VOID run with its own void event
            events = events + [{"type": "event", "seq": len(events), "vns": events[-1]["vns"], "member": 0xFFFFFFFF,
                                "tid": 0, "kind": "void", "detail": {"reason": "test"}}]
        path = self.dir / f"{case}.jsonl"
        write_log(path, case, events, void=void)
        return log_problem(read_log(path, CASES), case, RUNDEF["cases"][case])

    def test_the_expected_runs_pass(self):
        self.assertIsNone(self.problem("mqtt-v2.2.0", run_events("mqtt-v2.2.0")))
        self.assertIsNone(self.problem("mqtt-v2.3.0", run_events("mqtt-v2.3.0", None)))

    def test_connected_must_match_the_program_and_transport(self):
        for key, value in (("coremqtt", "v2.3.0"), ("send_bytes_per_call", 100), ("keep_alive_s", 1)):
            with self.subTest(key=key):
                events = run_events("mqtt-v2.2.0")
                events[0]["detail"][key] = value
                self.assertIn("connected", self.problem("mqtt-v2.2.0", events))

    def test_daily_samples_must_be_at_the_reported_day(self):
        events = run_events("mqtt-v2.3.0", None)
        for e in events:
            if e["kind"] == "uptime":
                e["vns"] = 0
        self.assertIn("uptime", self.problem("mqtt-v2.3.0", events))

    def test_v220_rules(self):
        early = run_events("mqtt-v2.2.0", 4_294_940_000)  # before the bug's span
        self.assertIn("outside", self.problem("mqtt-v2.2.0", early))
        no_fail = run_events("mqtt-v2.2.0", None)
        self.assertIn("want FAIL_DETECTED", self.problem("mqtt-v2.2.0", no_fail))
        other = run_events("mqtt-v2.2.0")
        other[-1]["detail"]["status"] = "MQTTRecvFailed"
        self.assertIn("status", self.problem("mqtt-v2.2.0", other))
        reason = run_events("mqtt-v2.2.0")
        reason[-1]["detail"]["reason"] = "MQTT_Publish failed"
        self.assertIn("reason", self.problem("mqtt-v2.2.0", reason))

    def test_v230_rules(self):
        failed = run_events("mqtt-v2.3.0")
        self.assertIn("want NO_FAILURE", self.problem("mqtt-v2.3.0", failed))
        short = run_events("mqtt-v2.3.0", None, horizon=50)
        self.assertIn("horizon", self.problem("mqtt-v2.3.0", short))
        late = run_events("mqtt-v2.3.0", None)
        late[-1]["vns"] += 1
        self.assertIn("not exactly day", self.problem("mqtt-v2.3.0", late))
        quiet = [e for e in run_events("mqtt-v2.3.0", None) if e["kind"] != "uptime" or e["detail"]["day"] < 60]
        for i, e in enumerate(quiet):
            e["seq"] = i
        self.assertIn("uptime events", self.problem("mqtt-v2.3.0", quiet))

    def test_a_second_thread_or_a_void_run_fails(self):
        evs = run_events("mqtt-v2.3.0", None)
        evs[3]["tid"] = 1
        self.assertIn("threads", self.problem("mqtt-v2.3.0", evs))
        self.assertIn("VOID", self.problem("mqtt-v2.3.0", run_events("mqtt-v2.3.0", None), void=True))

    def test_a_tampered_log_does_not_parse(self):
        path = self.dir / "t.jsonl"
        write_log(path, "mqtt-v2.3.0", run_events("mqtt-v2.3.0", None))
        path.write_text(path.read_text().replace('"day": 7,', '"day": 8,', 1))
        with self.assertRaisesRegex(ValueError, "normalized_sha256"):
            read_log(path, CASES)

    def receipts(self, prog_exit=None):
        binaries = {"mqtt-uptime-v2.2.0": "1" * 64, "mqtt-uptime-v2.3.0": "2" * 64}
        (self.dir / "surface-check.txt").write_text(
            "".join(f"file: build-qnx/realprog/{n} sha256 {h}\n" for n, h in binaries.items())
            + "exit: 0\n--- output ---\n"
            + "".join(f"build-qnx/realprog/{n}: PASS\n" for n in binaries)
            + "--- end ---\n")
        runs = []
        for case, fail in (("mqtt-v2.2.0", FAIL_MS), ("mqtt-v2.3.0", None)):
            for i in range(5):
                run_id = f"{case}-{i}"
                path = self.dir / f"{run_id}.jsonl"
                write_log(path, case, run_events(case, fail), run_id=run_id)
                exit_code = RUNDEF["cases"][case]["exit"] if prog_exit is None else prog_exit
                t = self.dir / f"{run_id}.launch.txt"
                t.write_text("guest command exit: 0\n--- output ---\nreal-hashes /tmp/ln/b ok\n"
                             "real-launch warp-run --lib /tmp/ln/b/libwarp.so --member 0 --events --one-thread\n"
                             "real-launch warpd --runmask 8 --admit-only 123 --exit-when-empty\n"
                             "warpd: reader self-test passed (x)\n"
                             f"real-status /tmp/ln/b/{run_id}.jsonl prog={exit_code} warpd=0\n--- end ---\n")
                spec = RUNDEF["cases"][case]
                footer = json.loads(path.read_text().splitlines()[-1])
                runs.append({"case": case, "run_id": run_id, "log": str(path),
                             "log_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                             "failure_vns": FAIL_MS * 10**6 if fail else None, "launch_problems": [],
                             "launch_transcript": str(t), "launch_transcript_sha256": hashlib.sha256(t.read_bytes()).hexdigest(),
                             "code_sha": "a" * 40, "guest_uname": "QNX test",
                             "qemu_cmd_sha256": hashlib.sha256(b"qemu-system-x86_64").hexdigest(),
                             "failure_day": round(FAIL_MS * 10**6 / DAY_NS, 6) if fail else None,
                             "events": footer["events"], "normalized_sha256": footer["normalized_sha256"],
                             "outcome": footer["outcome"], "guest_rc": 0, "verify_rc": 0,
                             "program_argv": [spec["binary"], *spec["args"]],
                             "prog_exit": spec["exit"], "warpd_exit": 0,
                             "warp_run_argv": "--lib /tmp/ln/b/libwarp.so --member 0 --events --one-thread".split(),
                             "warpd_argv": "--runmask 8 --admit-only 123 --exit-when-empty".split(),
                             "binary_sha256": binaries})
        return runs

    def check(self, runs):
        path = self.dir / "runs.json"
        path.write_text(json.dumps({"runs": runs}))
        with contextlib.redirect_stdout(io.StringIO()):
            return check_all(path, need_prereg=False)

    def test_five_runs_with_one_hash_each_case(self):
        self.assertTrue(self.check(self.receipts()))

    def test_an_exit_from_the_transcript_not_the_receipt(self):
        runs = self.receipts(prog_exit=0)
        for r in runs:
            r["prog_exit"] = 3  # a receipt field the checker must not trust
        self.assertFalse(self.check(runs))

    def test_a_missing_or_repeated_attempt_fails(self):
        runs = self.receipts()
        self.assertFalse(self.check(runs[1:]))
        self.assertFalse(self.check(runs[:5] + [runs[0]] + runs[6:]))
        missing = dict(runs[0], outcome="MISSING")
        self.assertFalse(self.check([missing] + runs[1:]))

    def test_receipt_must_agree_with_log_plan_and_transcript(self):
        runs = self.receipts()
        for key, value in (("code_sha", "0" * 40), ("outcome", "NO_FAILURE"), ("guest_rc", 1),
                           ("program_argv", ["mqtt-uptime-v2.3.0", "--days", "1"]), ("prog_exit", 1),
                           ("warpd_exit", 1), ("warp_run_argv", []), ("warpd_argv", []),
                           ("normalized_sha256", "0" * 64), ("failure_vns", 42), ("events", 1)):
            with self.subTest(key=key):
                self.assertFalse(self.check([{**runs[0], key: value}, *runs[1:]]))
        extra = dict(runs[0], case="other", run_id="extra", log="extra.jsonl")
        self.assertFalse(self.check([*runs, extra]))

    def test_missing_log_and_false_control_failure_give_verdicts(self):
        runs = self.receipts()
        with self.subTest("missing log"):
            self.assertFalse(self.check([dict(runs[0], log=str(self.dir / "missing")), *runs[1:]]))
        with self.subTest("control"):
            self.assertFalse(self.check([*runs[:-1], dict(runs[-1], failure_vns=42)]))

    def test_surface_check_needs_one_pass_per_binary(self):
        runs = self.receipts()
        path = self.dir / "surface-check.txt"
        header, output = path.read_text().split("--- output ---\n")
        for body in ("", output.replace("v2.3.0", "v2.2.0")):
            with self.subTest(body=body):
                path.write_text(header + "--- output ---\n" + body)
                self.assertFalse(self.check(runs))

    def test_surface_check_must_name_the_binaries_used(self):
        runs = self.receipts()
        for r in runs:
            r["binary_sha256"] = {"mqtt-uptime-v2.2.0": "3" * 64, "mqtt-uptime-v2.3.0": "2" * 64}
        self.assertFalse(self.check(runs))


if __name__ == "__main__":
    unittest.main()
