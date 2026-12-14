#!/usr/bin/env python3
"""Run the pre-registered real-program runs (coreMQTT under Long Night) on the QNX guest.

The rules are in docs/PREREG.md (2026-12-11, the real-program runs) and the
run plan in realprog/runs.json. Each run is launched the way a counted run is
(engine/run_counted.py, engine/guest/run1.sh): a private batch folder on the
guest (mkdir -m 700), the binaries pushed there, pulled back and hashed into
SUMS, re-hashed by realprog/guest/run_real.sh right before each launch;
warpd --admit-only for the launched process; warp-run --one-thread --events;
warpd writes the event log. Every log is kept, whatever its outcome; a log
without a result footer is closed as VOID here. Receipts go to
evidence/real-program/coremqtt/runs.json; tools/verify_realprog.py checks
them. tools/surface_check.py runs on both program binaries first, and its
output is kept next to the logs.

The binaries must come from a full engine/build.py at the pinned commit
(build-qnx/build-record.json). Real durations go to .private/timing/ only
(QNX licence 4.6(i)).

A repeat (--evidence-dir DIR, a new folder directly under evidence/) writes
its logs, receipts and surface check to DIR instead, leaving
evidence/real-program/coremqtt/ as it is.

Usage: python3 -I realprog/run_real.py [--case mqtt-v2.2.0|mqtt-v2.3.0 ...] [--runs N] [--evidence-dir DIR]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import posixpath
import re
import secrets
import shlex
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.run_counted import (build_record_problem, close_as_void, git, guest, has_footer,  # noqa: E402
                                qemu_command, sha256, stage_binaries)

RUNDEF = ROOT / "realprog" / "runs.json"
OUT = ROOT / "evidence" / "real-program" / "coremqtt"
SCRIPT = "realprog/guest/run_real.sh"
CODE_PATHS = ["realprog", "engine", "libwarp", "tools", "docs/PREREG.md"]
BINARIES = {
    "warpd": "build-qnx/engine/warpd",
    "warp-run": "build-qnx/engine/warp-run",
    "libwarp.so": "build-qnx/libwarp/libwarp.so",
    "mqtt-uptime-v2.2.0": "build-qnx/realprog/mqtt-uptime-v2.2.0",
    "mqtt-uptime-v2.3.0": "build-qnx/realprog/mqtt-uptime-v2.3.0",
}
RECEIPT_FORMAT = "longnight-real-receipt/1"


def launch_lines(stdout: str, remote_log: str, batch: str) -> tuple[dict, list[str]]:
    """What run_real.sh printed for this run, and why it cannot count (empty if it can)."""
    status = re.findall(rf"^real-status {re.escape(remote_log)} prog=(\d+) warpd=(\d+)$", stdout, re.M)
    hashed = re.findall(rf"^real-hashes {re.escape(batch)} ok$", stdout, re.M)
    warpd = re.findall(r"^real-launch warpd (.*)$", stdout, re.M)
    warp_run = re.findall(r"^real-launch warp-run (.*)$", stdout, re.M)
    why = []
    if len(status) != 1:
        why.append(f"{len(status)} status lines, want 1")
    if len(hashed) != 1:
        why.append(f"{len(hashed)} re-hash lines for {batch}, want 1")
    wd = warpd[0].split() if len(warpd) == 1 else None
    wr = warp_run[0].split() if len(warp_run) == 1 else None
    if wd is None or wd[:2] != ["--runmask", "8"] or "--admit-only" not in wd or "--exit-when-empty" not in wd:
        why.append(f"warpd launched with {wd}")
    if wr != ["--lib", f"{batch}/libwarp.so", "--member", "0", "--events", "--one-thread"]:
        why.append(f"warp-run launched with {wr}")
    if not re.search(r"^warpd: reader self-test passed", stdout, re.M):
        why.append("no warpd reader self-test line")
    prog, warpd_exit = (int(status[0][0]), int(status[0][1])) if len(status) == 1 else (None, None)
    return {"prog_exit": prog, "warpd_exit": warpd_exit, "warpd_argv": wd, "warp_run_argv": wr}, why


def new_run_id(case: str, index: int) -> tuple[str, datetime]:
    started = datetime.now(timezone.utc).replace(microsecond=0)
    return f"{case}-{index}-{started.strftime('%Y%m%dT%H%M%SZ')}", started


def one_run(case: str, spec: dict, run_id: str, started: datetime, uname: str, qemu_cmd: str, code_sha: str,
            batch: str) -> dict:
    header = {
        "type": "header", "format": "longnight-evidence/1", "run_id": run_id, "case": case,
        "scenario": "coremqtt-uptime", "seed": 0, "code_sha": code_sha, "guest_uname": uname,
        "qemu_cmd": qemu_cmd, "prereg_sha": git("log", "-1", "--format=%H", "--", "docs/PREREG.md"),
        "started_utc": started.isoformat().replace("+00:00", "Z"),
    }
    tmp = ROOT / ".private" / "runs"
    tmp.mkdir(parents=True, exist_ok=True)
    hdr_local = tmp / f"{run_id}.hdr"
    hdr_local.write_text(json.dumps(header, sort_keys=True, separators=(",", ":")) + "\n")
    remote_log, remote_hdr = f"{batch}/{run_id}.jsonl", f"{batch}/{run_id}.hdr"
    if guest("push", str(hdr_local), remote_hdr).returncode != 0:
        raise SystemExit(f"run_real: could not push the header for {run_id}")
    command = shlex.join([f"{batch}/run_real.sh", batch, remote_log, remote_hdr, spec["binary"], "--",
                          *spec["args"]])
    t0 = time.monotonic()
    res = guest("run", "--timeout", "7200", "--", command, timeout=7200)
    real_s = time.monotonic() - t0
    note = ""
    if res.returncode == 124:
        note = "guest command timed out; warpd stopped with SIGTERM"
        guest("run", "--timeout", "30", "--", "sudo -n slay -f warpd; sleep 2")
    out_dir = OUT / case
    out_dir.mkdir(parents=True, exist_ok=True)
    log = out_dir / f"{run_id}.jsonl"
    # The launch transcript (run_real.sh's output: hashes, launch arguments,
    # warpd's lines, the exit statuses; no real time) is kept next to the log,
    # and tools/verify_realprog.py reads the statuses from it, not from the receipt.
    transcript = out_dir / f"{run_id}.launch.txt"
    transcript.write_text(f"guest command exit: {res.returncode}\n--- output ---\n{res.stdout.strip()}\n--- end ---\n")
    if guest("pull", remote_log, str(log)).returncode != 0 or not log.exists():
        return {"run_id": run_id, "case": case, "log": log.relative_to(ROOT).as_posix(), "outcome": "MISSING",
                "launch_transcript": transcript.relative_to(ROOT).as_posix(),
                "launch_transcript_sha256": sha256(transcript), "launch_problems": ["the log could not be pulled"]}
    if not has_footer(log):
        close_as_void(log, note or "warpd exited without a result footer")
    (ROOT / ".private" / "timing").mkdir(parents=True, exist_ok=True)
    (ROOT / ".private" / "timing" / f"{run_id}.txt").write_text(
        f"real_s={real_s:.1f}\nguest_rc={res.returncode}\n{res.stdout}\n{res.stderr}\n")
    footer = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    status, why = launch_lines(res.stdout, remote_log, posixpath.dirname(remote_log))
    verify = subprocess.run(["python3", "-I", str(ROOT / "tools" / "verify_realprog.py"), "--log", str(log)],
                            capture_output=True, text=True)
    if res.returncode != 0:
        why.append(f"guest command exit {res.returncode}")
    if note:
        why.append(note)
    return {
        "run_id": run_id, "case": case, "log": log.relative_to(ROOT).as_posix(),
        "outcome": footer["outcome"], "failure_vns": footer["failure_vns"],
        "failure_day": None if footer["failure_vns"] is None else round(footer["failure_vns"] / 86_400e9, 6),
        "events": footer["events"], "normalized_sha256": footer["normalized_sha256"],
        "log_sha256": sha256(log), "guest_uname": uname, "program_argv": [spec["binary"], *spec["args"]],
        "launch_transcript": transcript.relative_to(ROOT).as_posix(), "launch_transcript_sha256": sha256(transcript),
        "qemu_cmd_sha256": hashlib.sha256(qemu_cmd.encode()).hexdigest(), "guest_rc": res.returncode,
        **status, "launch_problems": why,
        "verify": verify.stdout.strip() or verify.stderr.strip(), "verify_rc": verify.returncode,
    }


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--case", action="append")
    ap.add_argument("--runs", type=int)
    ap.add_argument("--evidence-dir", type=Path, metavar="DIR",
                    help="a new folder directly under evidence/ for this repeat")
    args = ap.parse_args(argv)
    if args.runs is not None and args.runs < 1:
        ap.error("--runs must be positive")
    global OUT
    if args.evidence_dir is not None:
        repeat = args.evidence_dir.resolve()
        if repeat.parent != (ROOT / "evidence").resolve() or repeat.exists():
            ap.error("--evidence-dir must be a new folder directly under evidence/")
        OUT = repeat
    rundef = json.loads(RUNDEF.read_text(encoding="utf-8"))
    cases = args.case or list(rundef["cases"])
    if not set(cases) <= set(rundef["cases"]):
        print(f"run_real: unknown case(s) {sorted(set(cases) - set(rundef['cases']))}")
        return 2
    runs = args.runs or rundef["runs_per_case"]
    if git("status", "--porcelain", "--", *CODE_PATHS):
        print("run_real: code paths have uncommitted changes; commit first so code_sha is true")
        return 2
    code_sha = git("rev-parse", "HEAD")
    with tempfile.TemporaryDirectory() as folder:
        return run_batch(rundef, cases, runs, code_sha, Path(folder))


def run_batch(rundef, cases, runs, code_sha, stage: Path) -> int:
    try:
        binaries = stage_binaries(ROOT, stage, BINARIES)
    except OSError as error:
        print(f"Could not stage binaries: {error}")
        return 2
    record = ROOT / "build-qnx" / "build-record.json"
    problem = build_record_problem(json.loads(record.read_text()) if record.exists() else None, code_sha,
                                   binaries, BINARIES)
    if problem:
        print(f"run_real: {problem}")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    surface = subprocess.run(["python3", "-I", str(ROOT / "tools" / "surface_check.py"),
                              *[BINARIES[rundef["cases"][c]["binary"]] for c in rundef["cases"]]],
                             cwd=stage, capture_output=True, text=True)
    (OUT / "surface-check.txt").write_text(
        f"code_sha: {code_sha}\n" +
        "".join(f"file: {BINARIES[n]} sha256 {binaries[n]}\n"
                for n in [rundef["cases"][c]["binary"] for c in rundef["cases"]]) +
        f"command: python3 -I tools/surface_check.py <both files>\nexit: {surface.returncode}\n"
        f"--- output ---\n{surface.stdout.strip()}\n--- end ---\n")
    if surface.returncode != 0:
        print("run_real: surface_check refused a program binary; see the surface-check file")
        return 1
    batch = f"/tmp/ln/real-{code_sha[:12]}-{secrets.token_hex(6)}"
    if guest("run", "--timeout", "30", "--", f"mkdir -p /tmp/ln && mkdir -m 700 {batch}").returncode != 0:
        print(f"run_real: could not make the batch folder {batch}")
        return 2
    for name, rel in BINARIES.items():
        if guest("push", str(stage / rel), f"{batch}/{name}", "--exec").returncode != 0:
            print(f"run_real: push of {name} failed")
            return 2
    if guest("push", str(ROOT / SCRIPT), f"{batch}/run_real.sh", "--exec").returncode != 0:
        return 2
    u = guest("run", "--timeout", "30", "--", "uname -a")
    uname = u.stdout.strip().splitlines()[-1] if u.returncode == 0 and u.stdout.strip() else ""
    if not uname.startswith("QNX "):
        print("run_real: could not read the guest uname")
        return 2
    qemu_cmd = qemu_command()
    back = stage / "pulled-back"
    back.mkdir(parents=True, exist_ok=True)
    for name in BINARIES:
        copy = back / name
        if guest("pull", f"{batch}/{name}", str(copy)).returncode != 0 or sha256(copy) != binaries[name]:
            print(f"run_real: {name} on the guest does not match the binary pushed")
            return 2
    sums = back / "SUMS"
    sums.write_text("".join(f"{binaries[n]} {n}\n" for n in BINARIES))
    if guest("push", str(sums), f"{batch}/SUMS").returncode != 0:
        return 2
    print(f"run_real: batch folder {batch}", flush=True)
    manifest_path = OUT / "runs.json"
    manifest = (json.loads(manifest_path.read_text()) if manifest_path.exists() else
                {"format": RECEIPT_FORMAT,
                 "about": "One receipt per real-program run, written by realprog/run_real.py; "
                          "check with python3 -I tools/verify_realprog.py.",
                 "runs": []})
    for case in cases:
        for i in range(1, runs + 1):
            # Each attempt is on record before it starts, so one that dies is a miss, not a gap.
            run_id, started = new_run_id(case, i)
            manifest["runs"].append({"run_id": run_id, "case": case, "outcome": "STARTED"})
            manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
            rec = one_run(case, rundef["cases"][case], run_id, started, uname, qemu_cmd, code_sha, batch)
            manifest["runs"].pop()
            if git("rev-parse", "HEAD") != code_sha:
                print("run_real: HEAD moved during the runs; stopping")
                return 2
            rec["code_sha"] = code_sha
            rec["binary_sha256"] = binaries
            manifest["runs"].append(rec)
            manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
            print(f"{rec['run_id']}: {rec['outcome']} day={rec.get('failure_day')} "
                  f"hash={str(rec.get('normalized_sha256'))[:16]} prog_exit={rec.get('prog_exit')} "
                  f"problems={rec['launch_problems']} verify: {rec.get('verify')}", flush=True)
    check = subprocess.run(["python3", "-I", str(ROOT / "tools" / "verify_realprog.py"), "--no-prereg",
                            "--runs", str(manifest_path)],
                           capture_output=True, text=True)
    print(check.stdout.strip())
    return check.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
