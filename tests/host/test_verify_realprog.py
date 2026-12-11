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

    def test_v220_rules(self):
        early = run_events("mqtt-v2.2.0", 4_294_940_000)  # before the bug's span
        self.assertIn("outside", self.problem("mqtt-v2.2.0", early))
        no_fail = run_events("mqtt-v2.2.0", None)
        self.assertIn("want FAIL_DETECTED", self.problem("mqtt-v2.2.0", no_fail))
        other = run_events("mqtt-v2.2.0")
        other[-1]["detail"]["status"] = "MQTTRecvFailed"
        self.assertIn("status", self.problem("mqtt-v2.2.0", other))

    def test_v230_rules(self):
        failed = run_events("mqtt-v2.3.0")
        self.assertIn("want NO_FAILURE", self.problem("mqtt-v2.3.0", failed))
        short = run_events("mqtt-v2.3.0", None, horizon=50)
        self.assertIn("horizon", self.problem("mqtt-v2.3.0", short))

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

    def test_five_runs_with_one_hash_each_case(self):
        runs = []
        for case, fail in (("mqtt-v2.2.0", FAIL_MS), ("mqtt-v2.3.0", None)):
            for i in range(5):
                path = self.dir / f"{case}-{i}.jsonl"
                write_log(path, case, run_events(case, fail), run_id=f"{case}-{i}")
                runs.append({"case": case, "run_id": f"{case}-{i}", "log": str(path),
                             "log_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                             "failure_vns": FAIL_MS * 10**6 if fail else None,
                             "prog_exit": RUNDEF["cases"][case]["exit"], "warpd_exit": 0,
                             "launch_problems": [], "verify_rc": 0})
        receipts = self.dir / "runs.json"
        receipts.write_text(json.dumps({"runs": runs}))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(check_all(receipts, need_prereg=False))
        runs[0]["prog_exit"] = 0
        receipts.write_text(json.dumps({"runs": runs}))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(check_all(receipts, need_prereg=False))
        runs[0]["prog_exit"] = 3
        receipts.write_text(json.dumps({"runs": runs[1:]}))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(check_all(receipts, need_prereg=False))


if __name__ == "__main__":
    unittest.main()
