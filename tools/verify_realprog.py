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
import re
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
# A 10 s keep-alive gives 8,640 PINGREQs a day; a floor below that checks the
# client kept pinging without pinning a count the PREREG does not state.
MIN_PINGS_PER_DAY = 8000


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
                    for key in ("run_id", "scenario", "code_sha", "guest_uname", "qemu_cmd", "prereg_sha", "started_utc"):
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
    # mqtt_uptime.c uses a ten-second keep-alive and a one-byte send limit.
    connected = {"coremqtt": spec["binary"].removeprefix("mqtt-uptime-"),
                 "keep_alive_s": 10, "send_bytes_per_call": 1}
    if kinds.count("connected") != 1 or canonical_event(events[0]["detail"]) != canonical_event(connected):
        return f"want one connected event with {connected}"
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
        if fail["detail"].get("reason") != "MQTT_ProcessLoop failed":
            return f"reason {fail['detail'].get('reason')!r}, want 'MQTT_ProcessLoop failed'"
        if kinds[-1] != "fail" or kinds.count("fail") != 1:
            return "the fail event is not the last and only one"
    else:
        if result["outcome"] != "NO_FAILURE":
            return f"outcome {result['outcome']}, want NO_FAILURE"
        last = events[-1]
        if last["kind"] != "horizon" or last["detail"].get("days") != spec["horizon_days"]:
            return f"the last event is {last['kind']} {last['detail']}, want horizon at {spec['horizon_days']} days"
        if last["vns"] != spec["horizon_days"] * DAY_NS:
            return f"the horizon event is at {last['vns']} ns, not exactly day {spec['horizon_days']}"
    # The client must have kept pinging every day (both 32-bit wraps
    # included): the broker's count of whole PINGREQs grows each day.
    days = [e for e in events if e["kind"] == "uptime"]
    want_days = int(run["fails"][0]["vns"] // DAY_NS) if run["fails"] else spec["horizon_days"]
    if [e["detail"].get("day") for e in days] != list(range(1, want_days + 1)):
        return "the uptime events do not cover every day once"
    if any(e["vns"] != day * DAY_NS for day, e in enumerate(days, 1)):
        return "an uptime event is not at the start of its reported day"
    pings = [0] + [e["detail"].get("pings") for e in days]
    if not all(_uint(b) and b - a >= MIN_PINGS_PER_DAY for a, b in zip(pings, pings[1:])):
        return f"the broker counted fewer than {MIN_PINGS_PER_DAY} pings on some day"
    return None


def prereg_problem(logs: list[tuple[Path, str]]) -> str | None:
    """Each log's header names a PREREG commit (prereg_sha). That commit must
    hold the real-program section and the run plan exactly as checked here, and
    come before the commit that added the log. docs/PREREG.md itself is
    append-only (tools/verify_evidence.py --prereg), so the rules cannot have
    changed after it."""
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    plan = RUNDEF.read_text(encoding="utf-8").strip()
    for log, prereg in logs:
        try:
            text = git("show", f"{prereg}:docs/PREREG.md")
            plan_then = git("show", f"{prereg}:realprog/runs.json")
        except subprocess.CalledProcessError:
            return f"{log.name}: its prereg_sha {prereg[:12]} does not hold docs/PREREG.md and realprog/runs.json"
        if PREREG_HEADING not in text:
            return f"{log.name}: docs/PREREG.md at {prereg[:12]} has no real-program section"
        if plan_then != plan:
            return f"{log.name}: realprog/runs.json at {prereg[:12]} differs from the plan checked here"
        added = git("log", "--diff-filter=A", "--format=%H", "--", log.relative_to(ROOT).as_posix()).splitlines()
        if not added:
            return f"{log.relative_to(ROOT)} is not committed"
        commit = added[-1]
        if commit == prereg or git("merge-base", prereg, commit) != prereg:
            return f"the PREREG commit {prereg[:12]} does not precede {commit[:12]}, which added {log.name}"
    return None


def transcript_problem(r: dict, spec: dict, batch_dirs: set) -> str | None:
    """Read the exits and launch from run_real.sh's own output, not from the receipt."""
    path = ROOT / r.get("launch_transcript", "")
    if not r.get("launch_transcript") or not path.is_file():
        return "no launch transcript"
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != r.get("launch_transcript_sha256"):
        return "the launch transcript differs from its receipt"
    text = data.decode("utf-8")
    if not text.startswith("guest command exit: 0\n"):
        return "the guest command did not exit 0"
    status = re.findall(rf"^real-status (/\S+)/{re.escape(r['run_id'])}\.jsonl prog=(\d+) warpd=(\d+)$", text, re.M)
    if len(status) != 1:
        return f"{len(status)} status lines for this run, want 1"
    batch, prog, warpd = status[0][0], int(status[0][1]), int(status[0][2])
    batch_dirs.add(batch)
    if prog != spec["exit"] or warpd != 0:
        return f"exits prog={prog} warpd={warpd}, want prog={spec['exit']} warpd=0"
    if len(re.findall(rf"^real-hashes {re.escape(batch)} ok$", text, re.M)) != 1:
        return "no single re-hash line for the run's batch folder"
    launch = re.findall(r"^real-launch warp-run (.*)$", text, re.M)
    if launch != [f"--lib {batch}/libwarp.so --member 0 --events --one-thread"]:
        return f"warp-run launched with {launch}"
    wd = re.findall(r"^real-launch warpd (.*)$", text, re.M)
    if len(wd) != 1 or not re.fullmatch(r"--runmask 8 --admit-only \d+ --exit-when-empty", wd[0]):
        return f"warpd launched with {wd}"
    if (r.get("warp_run_argv") != launch[0].split() or r.get("warpd_argv") != wd[0].split()
            or r.get("prog_exit") != prog or r.get("warpd_exit") != warpd or r.get("guest_rc") != 0):
        return "the receipt disagrees with the launch transcript"
    if len(re.findall(r"^warpd: reader self-test passed", text, re.M)) != 1:
        return "no warpd reader self-test line"
    return None


def surface_problem(receipts: list, folder: Path) -> str | None:
    """surface_check ran, passed, and read the program binaries every run used."""
    path = folder / "surface-check.txt"
    if not path.is_file():
        return "no surface-check.txt next to the runs"
    text = path.read_text(encoding="utf-8")
    header, _, output = text.partition("\n--- output ---\n")
    if re.findall(r"^exit: (.*)$", header, re.M) != ["0"] or re.search(r": FAIL$", text, re.M):
        return "surface_check did not pass"
    read = re.findall(r"^file: build-qnx/realprog/(\S+) sha256 ([0-9a-f]{64})$", header, re.M)
    plan = json.loads(RUNDEF.read_text(encoding="utf-8"))
    names = sorted(spec["binary"] for spec in plan["cases"].values())
    if sorted(name for name, _ in read) != names:
        return "surface_check did not hash each program once"
    results, end, _ = output.partition("\n--- end ---")
    if not end or sorted(results.splitlines()) != [f"build-qnx/realprog/{name}: PASS" for name in names]:
        return "surface_check needs one PASS per program"
    binaries = {json.dumps(r.get("binary_sha256"), sort_keys=True) for r in receipts}
    if len(binaries) != 1:
        return "the runs name different binaries"
    used = json.loads(binaries.pop()) or {}
    for name, digest in read:
        if used.get(name) != digest:
            return f"surface_check read {name} {digest[:12]}, the runs used {str(used.get(name))[:12]}"
    return None


def check_all(receipts_path: Path, need_prereg: bool = True) -> bool:
    rundef = json.loads(RUNDEF.read_text(encoding="utf-8"))
    receipts = json.loads(receipts_path.read_text(encoding="utf-8"))
    ok = True
    logs = []
    batch_dirs: set = set()
    ids = [r.get("run_id") for r in receipts["runs"]]
    paths = [str((ROOT / r.get("log", "")).resolve()) for r in receipts["runs"]]
    if len(set(ids)) != len(ids) or len(set(paths)) != len(paths):
        print("receipts: a run id or log appears more than once: FAIL")
        ok = False
    if any(r.get("case") not in rundef["cases"] for r in receipts["runs"]):
        print("receipts: unknown case: FAIL")
        ok = False
    for case, spec in rundef["cases"].items():
        recs = [r for r in receipts["runs"] if r.get("case") == case]
        digests = set()
        days = set()
        problems = []
        if len(recs) != rundef["runs_per_case"]:
            problems.append(f"{len(recs)} attempts on record, want {rundef['runs_per_case']}")
        for r in recs:
            if r.get("outcome") in ("MISSING", "STARTED"):
                problems.append(f"{r.get('run_id')}: no log ({r.get('outcome')}), a miss")
                continue
            log = ROOT / r["log"]
            try:
                if hashlib.sha256(log.read_bytes()).hexdigest() != r["log_sha256"]:
                    problems.append(f"{log.name}: bytes differ from the receipt")
                    continue
                run = read_log(log, set(rundef["cases"]))
            except (OSError, ValueError) as error:
                problems.append(str(error))
                continue
            header, result = run["header"], run["result"]
            failure = result["failure_vns"]
            day = round(failure / DAY_NS, 6) if _uint(failure) else None
            if day is not None:
                days.add(day)
            expected = {key: header[key] for key in ("case", "run_id", "code_sha", "guest_uname")}
            expected.update({key: result[key] for key in ("events", "outcome", "failure_vns", "normalized_sha256")})
            expected.update(program_argv=[spec["binary"], *spec["args"]], failure_day=day, verify_rc=0,
                            qemu_cmd_sha256=hashlib.sha256(header["qemu_cmd"].encode()).hexdigest())
            for key, value in expected.items():
                if key not in r or r[key] != value or type(r[key]) is not type(value):
                    problems.append(f"{log.name}: receipt {key} disagrees with the run")
            logs.append((log, run["header"]["prereg_sha"]))
            why = log_problem(run, case, spec) or transcript_problem(r, spec, batch_dirs)
            if why:
                problems.append(f"{log.name}: {why}")
            if r.get("launch_problems") != []:
                problems.append(f"{log.name}: the runner refused it: {r.get('launch_problems')}")
            digests.add(run["digest"])
        if len(digests) > 1:
            problems.append(f"{len(digests)} different normalized hashes, want one")
        verdict = "PASS" if not problems else "FAIL"
        print(f"{case}: {len(recs)} runs, {len(digests)} hash(es)"
              + (f", failure day {sorted(days)}" if days else "") + f": {verdict}")
        for p in problems:
            print(f"  {p}")
        ok &= not problems
    why = surface_problem([r for r in receipts["runs"] if r.get("outcome") not in ("MISSING", "STARTED")],
                          receipts_path.parent)
    print(f"surface_check: {'PASS' if why is None else 'FAIL: ' + why}")
    ok &= why is None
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
