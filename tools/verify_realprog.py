#!/usr/bin/env python3
"""Check the real-program runs (coreMQTT under Long Night) against their pre-registered rules.

The rules are in docs/PREREG.md (2026-12-11, the real-program runs) and
realprog/runs.json. A log is warpd's longnight-evidence/1 file; a receipt in
evidence/real-program/coremqtt/runs.json binds each log's exact bytes to the
run that made it (realprog/run_real.py).

For the v2.2.0 case (before the fix): the run's first `fail` event says
MQTT_ProcessLoop failed with MQTTSendFailed, at a virtual day in the
pre-registered window and with coreMQTT's 32-bit getTime() inside the last
20,000 ms before it wraps; the program exited 3. For the v2.3.0 case (with the
fix): no `fail` event, and the last event is `horizon` at the pre-registered
day; the program exited 0. Every run: warpd exited 0, one member (slot 0),
one thread, not VOID. Each case: 5 runs, all with the same normalized event
hash. The PREREG section that states these rules must come before the
commit that added the logs.

Usage: python3 -I tools/verify_realprog.py [--log FILE ...] [--runs RUNS_JSON]
  --log FILE   check one log on its own (used by realprog/run_real.py)
  default      check every case in evidence/real-program/coremqtt/runs.json
Standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from tools.verify_evidence import (EVENT, FORMAT, HEADER, RESULT, SHA, UTC, WARPD_MEMBER,  # noqa: E402
                                   _event, _reject_constant, _require, _text, _uint, _unique_object,
                                   _whole_code_points, canonical_event)

RUNDEF = ROOT / "realprog" / "runs.json"
RECEIPTS = ROOT / "evidence" / "real-program" / "coremqtt" / "runs.json"
DAY_NS = 86_400 * 10**9
PREREG_HEADING = "## 2026-12-11: the real-program runs (stated before they run)"


def read_log(path: Path, cases: set[str]) -> dict:
    """Parse one warpd log; return its header, outcome, events and digest."""
    header = result = None
    events = []
    digest = hashlib.sha256()
    last_seq = last_vns = -1
    with path.open(encoding="utf-8") as stream:
        for n, line in enumerate(stream, 1):
            try:
                record = json.loads(line, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
                _require(isinstance(record, dict) and _whole_code_points(record), "expected a JSON object")
                _require(result is None, "data after the result footer")
                if n == 1:
                    _require(record.keys() == HEADER and record.get("type") == "header", "invalid header fields")
                    _require(record["format"] == FORMAT, "unsupported evidence format")
                    _require(record["case"] in cases, f"unknown case {record['case']!r}")
                    for key in ("run_id", "scenario", "code_sha", "guest_uname", "prereg_sha", "started_utc"):
                        _require(_text(record[key]), f"header {key} must be a nonempty string")
                    for key in ("code_sha", "prereg_sha"):
                        _require(SHA.fullmatch(record[key]) is not None, f"invalid {key}")
                    _require(UTC.fullmatch(record["started_utc"]) is not None, "started_utc must be UTC ISO 8601")
                    header = record
                elif record.get("type") == "result":
                    _require(record.keys() == RESULT, "invalid result fields")
                    result = record
                else:
                    _event(record)
                    _require(record.keys() == EVENT, "invalid event fields")
                    _require(record["seq"] > last_seq and record["vns"] >= last_vns, "events out of order")
                    last_seq, last_vns = record["seq"], record["vns"]
                    if events:
                        digest.update(b"\n")
                    digest.update(canonical_event(record))
                    events.append(record)
            except ValueError as error:
                raise ValueError(f"{path.name} line {n}: {error}") from error
    _require(header is not None and result is not None, f"{path.name}: missing header or result footer")
    _require(_uint(result["events"]) and result["events"] == len(events), f"{path.name}: event count mismatch")
    _require(result["normalized_sha256"] == digest.hexdigest(), f"{path.name}: normalized_sha256 mismatch")
    fails = [e for e in events if e["kind"] == "fail"]
    want = "VOID" if any(e["kind"] in ("void", "uncovered") for e in events) else \
        "FAIL_DETECTED" if fails else "NO_FAILURE"
    _require(result["outcome"] == want, f"{path.name}: outcome {result['outcome']}, the events say {want}")
    _require(result["failure_vns"] == (fails[0]["vns"] if fails and want != "VOID" else None) or want == "VOID",
             f"{path.name}: failure_vns does not match the first fail event")
    return {"header": header, "result": result, "events": events, "digest": digest.hexdigest(), "fails": fails}


def log_problem(run: dict, case: str, spec: dict) -> str | None:
    """Why one parsed log does not meet its case's rule, or None."""
    events, result = run["events"], run["result"]
    members = {e["member"] for e in events if e["member"] != WARPD_MEMBER}
    tids = {e["tid"] for e in events if e["member"] != WARPD_MEMBER}
    if result["outcome"] == "VOID":
        return "the run is VOID"
    if members != {0} or tids != {0}:
        return f"member slots {sorted(members)} and threads {sorted(tids)}; want one member, one thread"
    kinds = [e["kind"] for e in events]
    if not kinds or kinds[0] != "connected":
        return "the first event is not `connected`"
    if spec["expect"] == "FAIL_DETECTED":
        if result["outcome"] != "FAIL_DETECTED":
            return f"outcome {result['outcome']}, want FAIL_DETECTED"
        fail = run["fails"][0]
        day = fail["vns"] / DAY_NS
        lo, hi = spec["fail_day_window"]
        if not lo <= round(day, 6) <= hi:
            return f"failure at day {day:.6f}, outside [{lo}, {hi}]"
        gt = fail["detail"].get("get_time_ms")
        glo, ghi = spec["fail_get_time_ms_window"]
        if not (_uint(gt) and glo <= gt <= ghi):
            return f"getTime() {gt} at the failure, outside [{glo}, {ghi}]"
        if fail["detail"].get("status") != spec["fail_status"]:
            return f"status {fail['detail'].get('status')!r}, want {spec['fail_status']!r}"
        if kinds[-1] != "fail" or kinds.count("fail") != 1:
            return "the fail event is not the last and only one"
    else:
        if result["outcome"] != "NO_FAILURE":
            return f"outcome {result['outcome']}, want NO_FAILURE"
        last = events[-1]
        if last["kind"] != "horizon" or last["detail"].get("days") != spec["horizon_days"]:
            return f"the last event is {last['kind']} {last['detail']}, want horizon at {spec['horizon_days']} days"
        if last["vns"] < spec["horizon_days"] * DAY_NS:
            return "the horizon event comes before the horizon day"
    return None


def prereg_problem(logs: list[Path]) -> str | None:
    """The PREREG section stating these runs must be in a commit before the one that added each log."""
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    stated = git("log", "--format=%H", "-S", PREREG_HEADING, "--", "docs/PREREG.md").splitlines()
    if not stated:
        return "docs/PREREG.md has no commit adding the real-program section"
    first = stated[-1]
    for log in logs:
        added = git("log", "--diff-filter=A", "--format=%H", "--", log.relative_to(ROOT).as_posix()).splitlines()
        if not added:
            return f"{log.relative_to(ROOT)} is not committed"
        commit = added[-1]
        if commit == first or git("merge-base", first, commit) != first:
            return f"the PREREG section ({first[:12]}) does not precede {commit[:12]}, which added {log.name}"
    return None


def check_all(receipts_path: Path, need_prereg: bool = True) -> bool:
    rundef = json.loads(RUNDEF.read_text(encoding="utf-8"))
    receipts = json.loads(receipts_path.read_text(encoding="utf-8"))
    ok = True
    logs = []
    for case, spec in rundef["cases"].items():
        recs = [r for r in receipts["runs"] if r["case"] == case]
        digests = set()
        problems = []
        if len(recs) != rundef["runs_per_case"]:
            problems.append(f"{len(recs)} runs, want {rundef['runs_per_case']}")
        for r in recs:
            log = ROOT / r["log"]
            logs.append(log)
            try:
                if hashlib.sha256(log.read_bytes()).hexdigest() != r["log_sha256"]:
                    problems.append(f"{log.name}: bytes differ from the receipt")
                    continue
                run = read_log(log, set(rundef["cases"]))
            except (OSError, ValueError) as error:
                problems.append(str(error))
                continue
            if run["header"]["case"] != case or run["header"]["run_id"] != r["run_id"]:
                problems.append(f"{log.name}: header names another run")
            why = log_problem(run, case, spec)
            if why:
                problems.append(f"{log.name}: {why}")
            if r.get("launch_problems") != [] or r.get("verify_rc") != 0:
                problems.append(f"{log.name}: the runner refused it: {r.get('launch_problems')}, "
                                f"verify rc {r.get('verify_rc')}")
            if r.get("prog_exit") != spec["exit"] or r.get("warpd_exit") != 0:
                problems.append(f"{log.name}: exits prog={r.get('prog_exit')} warpd={r.get('warpd_exit')}, "
                                f"want prog={spec['exit']} warpd=0")
            digests.add(run["digest"])
        if len(digests) > 1:
            problems.append(f"{len(digests)} different normalized hashes, want one")
        verdict = "PASS" if not problems else "FAIL"
        days = sorted({round(json.loads((ROOT / r['log']).read_text().splitlines()[-1])["failure_vns"] / DAY_NS, 6)
                       for r in recs if r.get("failure_vns") is not None})
        print(f"{case}: {len(recs)} runs, {len(digests)} hash(es)"
              + (f", failure day {days}" if days else "") + f": {verdict}")
        for p in problems:
            print(f"  {p}")
        ok &= not problems
    if need_prereg:
        why = prereg_problem(logs)
        print(f"prereg: {'PASS' if why is None else 'FAIL: ' + why}")
        ok &= why is None
    print(f"verdict: {'PASS' if ok else 'FAIL'}")
    return ok


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", action="append", type=Path, default=[])
    ap.add_argument("--runs", type=Path, default=RECEIPTS)
    ap.add_argument("--no-prereg", action="store_true", help="skip the git order check (uncommitted logs)")
    args = ap.parse_args(argv)
    rundef = json.loads(RUNDEF.read_text(encoding="utf-8"))
    if args.log:
        ok = True
        for log in args.log:
            try:
                run = read_log(log, set(rundef["cases"]))
                case = run["header"]["case"]
                why = log_problem(run, case, rundef["cases"][case])
            except (OSError, ValueError) as error:
                case, why = "?", str(error)
            print(f"{log.name}: {case}: {'PASS' if why is None else 'FAIL: ' + why}")
            ok &= why is None
        return 0 if ok else 1
    return 0 if check_all(args.runs, not args.no_prereg) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
