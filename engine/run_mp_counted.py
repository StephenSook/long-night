#!/usr/bin/env python3
"""Run the counted multi-process runs of docs/PREREG.md on the Long Night QNX guest.

The runs of the section "2026-12-11: counted runs with several processes and
threads": tests/guest/mp_group under one warpd --hold --closed-group, launched
by engine/guest/run_mp.sh, five runs per case of scenarios/runs/mp-counted.json.

For each run: write a longnight-evidence/1 header (run id, case, scenario
"mp_group", code SHA, guest uname, QEMU command, PREREG SHA, start time), push
it, run run_mp.sh, pull warpd's log into <out>/<case>/ (default
evidence/counted-mp/), and record a receipt in <out>/runs.json (format
longnight-mp-receipt/1). Every run is kept, whatever its outcome; a log without
a result footer is closed here as VOID, with a void event that says the runner
wrote it. After the runs, tools/verify_evidence.py --counted-mp checks them.

The binaries are first copied to a private staging folder and hashed once;
those hashes are checked against build-qnx/build-record.json (a full
engine/build.py at the pinned commit), and the staged copies, never build-qnx/,
are what is pushed, so a rebuild during the runs cannot swap them. The batch
folder is /tmp/ln/batch-mp-<commit>-<random> (mkdir -m 700): the binaries and
run_mp.sh are pushed there, pulled back and re-hashed, and their hashes
written to SUMS; run_mp.sh re-hashes them before each launch. Code paths must
be committed. An attempt that leaves no log still gets a receipt (outcome
NO_LOG), so no attempt disappears.

Real durations are not written anywhere in evidence (QNX licence 4.6(i)); the
pass rules use virtual time only.

Usage: python3 -I engine/run_mp_counted.py [--case mp-ties ...] [--runs N] [--out DIR] [--skip-build] [--smoke]
--smoke writes to .private/smoke-mp/ and allows uncommitted code; smoke runs are never counted.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import secrets
import shlex
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.run_counted import (build_record_problem, close_as_void, git, guest, has_footer,  # noqa: E402
                                qemu_command, sha256)
from tools.verify_evidence import MP_RECEIPT_FORMAT, read_run  # noqa: E402

PLAN = ROOT / "scenarios" / "runs" / "mp-counted.json"
GUEST_DIR = "/tmp/ln"
BINARIES = {
    "warpd": "build-qnx/engine/warpd",
    "warp-run": "build-qnx/engine/warp-run",
    "libwarp.so": "build-qnx/libwarp/libwarp.so",
    "mp_group": "build-qnx/tests/mp_group",
}
SCRIPT = "engine/guest/run_mp.sh"
CODE_PATHS = ["engine", "libwarp", "tests/guest", "scenarios", "tools", "docs/PREREG.md"]


def parse_guest_output(stdout: str, remote_log: str, batch: str) -> dict:
    """What run_mp.sh printed for one run: launch lines, statuses, warpd's lines."""
    warpd = re.findall(r"^runmp-launch warpd (.*)$", stdout, re.M)
    members = [re.findall(rf"^runmp-launch warp-run{i} (.*)$", stdout, re.M) for i in (0, 1)]
    status = re.findall(rf"^runmp-status {re.escape(remote_log)} m0=(\S+) m1=(\S+) warpd=(\S+)$", stdout, re.M)
    hashed = re.findall(rf"^runmp-hashes {re.escape(batch)} ok$", stdout, re.M)
    mode = re.findall(r"^warpd: mode (.*)$", stdout, re.M)
    member_argv = [m[0].split() for m in members if len(m) == 1]
    exits = None
    if len(status) == 1:
        exits = [int(x) for x in status[0][:2] if x != "-"]
    return {
        "warpd_argv": warpd[0].split() if len(warpd) == 1 else None,
        "member_argv": member_argv,
        "member_exits": exits,
        "warpd_exit": int(status[0][2]) if len(status) == 1 else None,
        "warpd_selftest": "passed" if re.search(r"^warpd: reader self-test passed", stdout, re.M) else "missing",
        "warpd_mode": mode[0].strip() if len(mode) == 1 else None,
        "hashes_line": len(hashed) == 1,
        "status_lines": len(status),
    }


def runner_verdict(parsed: dict, guest_rc: int, verify_ok: bool, note: str, smoke: bool) -> tuple[str, str]:
    """COUNTED when the run is a well-formed attempt: the case's pass rule is checked by the verifier."""
    why = [w for w in (
        note,
        "smoke run, never counted" if smoke else "",
        f"{parsed['status_lines']} status lines for this run, want 1" if parsed["status_lines"] != 1 else "",
        "no binary re-hash line for this batch" if not parsed["hashes_line"] else "",
        f"guest command exit {guest_rc}, want 0" if guest_rc != 0 else "",
        f"warpd exit {parsed['warpd_exit']}, want 0" if parsed["warpd_exit"] != 0 else "",
        "warpd's reader self-test did not pass" if parsed["warpd_selftest"] != "passed" else "",
        "the log does not read" if not verify_ok else "",
    ) if w]
    return ("SMOKE" if smoke else "VOID" if why else "COUNTED"), "; ".join(why)


def one_run(case: str, spec: dict, index: int, uname: str, qemu_cmd: str, out_root: Path, smoke: bool,
            code_sha: str, batch: str) -> dict:
    started = datetime.now(timezone.utc).replace(microsecond=0)
    run_id = f"{case}-{index}-{started.strftime('%Y%m%dT%H%M%SZ')}"
    header = {
        "type": "header", "format": "longnight-evidence/1", "run_id": run_id, "case": case,
        "scenario": "mp_group", "seed": 0, "code_sha": code_sha, "guest_uname": uname, "qemu_cmd": qemu_cmd,
        "prereg_sha": git("log", "-1", "--format=%H", "--", "docs/PREREG.md"),
        "started_utc": started.isoformat().replace("+00:00", "Z"),
    }
    tmp = ROOT / ".private" / "runs-mp"
    tmp.mkdir(parents=True, exist_ok=True)
    hdr_local = tmp / f"{run_id}.hdr"
    hdr_local.write_text(json.dumps(header, sort_keys=True, separators=(",", ":")) + "\n")
    remote_log, remote_hdr = f"{batch}/{run_id}.jsonl", f"{batch}/{run_id}.hdr"
    if guest("push", str(hdr_local), remote_hdr).returncode != 0:
        raise SystemExit(f"run_mp_counted: could not push the header for {run_id}")
    command = shlex.join([f"{batch}/run_mp.sh", batch, remote_log, remote_hdr, spec["mode"], str(spec["rounds"])])
    res = guest("run", "--timeout", "1800", "--", command, timeout=1800)
    (ROOT / ".private" / "runs-mp" / f"{run_id}.out").write_text(f"guest_rc={res.returncode}\n{res.stdout}\n{res.stderr}\n")
    note = ""
    if res.returncode == 124:
        slay = guest("run", "--timeout", "30", "--", "sudo -n slay -f warpd; sleep 2; if [ -e /dev/warp ]; then exit 1; fi")
        note = ("guest command timed out; warpd stopped with SIGTERM" if slay.returncode == 0 else
                "guest command timed out; warpd could not be stopped")
    out_dir = out_root / case
    out_dir.mkdir(parents=True, exist_ok=True)
    log = out_dir / f"{run_id}.jsonl"
    pulled = guest("pull", remote_log, str(log))
    if pulled.returncode != 0 or not log.exists() or log.stat().st_size == 0:
        # No usable log: the attempt is still recorded, so it counts against its
        # case. Whatever bytes arrived are kept privately for diagnosis.
        why = "the log could not be pulled" if pulled.returncode != 0 else "no log was written"
        if log.exists():
            log.replace(ROOT / ".private" / "runs-mp" / f"{run_id}.partial.jsonl")
            why += f"; partial bytes kept privately as .private/runs-mp/{run_id}.partial.jsonl"
        return {"run_id": run_id, "case": case, "log": log.relative_to(ROOT).as_posix(), "batch": batch,
                "outcome": "NO_LOG", "guest_uname": uname, "guest_rc": res.returncode,
                "qemu_cmd_sha256": hashlib.sha256(qemu_cmd.encode()).hexdigest(),
                "runner_verdict": "VOID", "runner_note": "; ".join(filter(None, [note, why]))}
    if not has_footer(log):
        close_as_void(log, note or "warpd exited without a result footer")
    footer = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    try:
        read_run(log)
        verify_ok = True
    except (OSError, ValueError):
        verify_ok = False
    parsed = parse_guest_output(res.stdout, remote_log, batch)
    verdict, why = runner_verdict(parsed, res.returncode, verify_ok, note, smoke)
    return {
        "run_id": run_id, "case": case, "log": log.relative_to(ROOT).as_posix(), "batch": batch,
        "outcome": footer["outcome"], "events": footer["events"], "normalized_sha256": footer["normalized_sha256"],
        "log_sha256": sha256(log), "guest_uname": uname,
        "qemu_cmd_sha256": hashlib.sha256(qemu_cmd.encode()).hexdigest(), "guest_rc": res.returncode,
        "warpd_argv": parsed["warpd_argv"], "member_argv": parsed["member_argv"],
        "member_exits": parsed["member_exits"], "warpd_exit": parsed["warpd_exit"],
        "warpd_selftest": parsed["warpd_selftest"], "warpd_mode": parsed["warpd_mode"],
        "runner_verdict": verdict, "runner_note": why,
    }


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    ap.add_argument("--case", action="append", choices=sorted(plan["cases"]))
    ap.add_argument("--runs", type=int)
    ap.add_argument("--out", default="evidence/counted-mp")
    ap.add_argument("--skip-build", action="store_true")
    ap.add_argument("--smoke", action="store_true")
    args = ap.parse_args(argv)
    if args.runs is not None and args.runs < 1:
        ap.error("--runs must be positive")
    cases = args.case or list(plan["cases"])
    runs = args.runs or plan["runs_per_case"]

    out_root = ROOT / ".private" / "smoke-mp" if args.smoke else (ROOT / args.out).resolve()
    if not args.smoke and not out_root.is_relative_to(ROOT / "evidence"):
        print("run_mp_counted: --out must be a folder under evidence/")
        return 2
    manifest_path = out_root / "runs.json"
    manifest = (json.loads(manifest_path.read_text()) if manifest_path.exists() else
                {"format": MP_RECEIPT_FORMAT,
                 "about": "One receipt per counted multi-process run, written by engine/run_mp_counted.py; "
                          "check with tools/verify_evidence.py --counted-mp this-file.",
                 "runs": []})
    if manifest.get("format") != MP_RECEIPT_FORMAT:
        print(f"run_mp_counted: {manifest_path} is not a {MP_RECEIPT_FORMAT} file")
        return 2
    if not args.smoke:
        for case in set(cases):
            prior = sum(r["case"] == case for r in manifest["runs"])
            if prior + cases.count(case) * runs > plan["runs_per_case"]:
                print(f"run_mp_counted: too many attempts for {case}. Use --out with a fresh folder.")
                return 2

    dirty = git("status", "--porcelain", "--", *CODE_PATHS)
    if dirty and not args.smoke:
        print(f"run_mp_counted: code paths have uncommitted changes; commit first so code_sha is true:\n{dirty}")
        return 2
    code_sha = git("rev-parse", "HEAD")
    if not args.skip_build:
        build = ["python3", "-I", str(ROOT / "engine" / "build.py")]
        if args.smoke:
            build.append("--worktree")
        if subprocess.run(build).returncode != 0:
            return 2
    # Stage the binaries once: everything after this uses the staged copies.
    stage = ROOT / ".private" / "runs-mp" / f"stage-{code_sha[:12]}-{secrets.token_hex(4)}"
    stage.mkdir(parents=True)
    staged = {}
    for name, rel in BINARIES.items():
        staged[name] = stage / name
        shutil.copy2(ROOT / rel, staged[name])
    binaries = {name: sha256(path) for name, path in staged.items()}
    built = ROOT / "build-qnx" / "build-record.json"
    problem = build_record_problem(json.loads(built.read_text()) if built.exists() else None, code_sha,
                                   binaries, BINARIES)
    if problem and not args.smoke:
        print(f"run_mp_counted: {problem}")
        return 2
    batch = f"{GUEST_DIR}/batch-mp-{code_sha[:12]}-{secrets.token_hex(6)}"
    if guest("run", "--timeout", "30", "--", f"mkdir -p {GUEST_DIR} && mkdir -m 700 {batch}").returncode != 0:
        print(f"run_mp_counted: could not make the batch folder {batch}")
        return 2
    for name, path in staged.items():
        if guest("push", str(path), f"{batch}/{name}", "--exec").returncode != 0:
            print(f"run_mp_counted: push of {name} failed")
            return 2
    if guest("push", str(ROOT / SCRIPT), f"{batch}/run_mp.sh", "--exec").returncode != 0:
        return 2
    u = guest("run", "--timeout", "30", "--", "uname -a")
    uname = u.stdout.strip().splitlines()[-1] if u.returncode == 0 and u.stdout.strip() else ""
    if not uname.startswith("QNX "):
        print("run_mp_counted: could not read the guest uname")
        return 2
    qemu_cmd = qemu_command()
    back = ROOT / ".private" / "runs-mp" / "pulled-back"
    back.mkdir(parents=True, exist_ok=True)
    for name in BINARIES:
        copy = back / name
        if guest("pull", f"{batch}/{name}", str(copy)).returncode != 0 or sha256(copy) != binaries[name]:
            print(f"run_mp_counted: {name} on the guest does not match the binary pushed")
            return 2
    sums = back / "SUMS"
    sums.write_text("".join(f"{binaries[name]} {name}\n" for name in BINARIES))
    if guest("push", str(sums), f"{batch}/SUMS").returncode != 0:
        print("run_mp_counted: push of SUMS failed")
        return 2
    print(f"run_mp_counted: batch folder {batch}", flush=True)

    for case in cases:
        spec = plan["cases"][case]
        for i in range(1, runs + 1):
            rec = one_run(case, spec, i, uname, qemu_cmd, out_root, args.smoke, code_sha, batch)
            rec["code_sha"] = code_sha
            rec["binary_sha256"] = binaries
            manifest["runs"].append(rec)  # recorded before anything else can stop the runner
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
            if git("rev-parse", "HEAD") != code_sha:
                print("run_mp_counted: HEAD moved during the runs; stopping (commit nothing while runs are going)")
                return 2
            print(f"{rec['run_id']}: {rec['outcome']} hash={str(rec.get('normalized_sha256'))[:16]} "
                  f"exits={rec.get('member_exits')} warpd={rec.get('warpd_exit')} verdict={rec['runner_verdict']} "
                  f"{rec['runner_note']}", flush=True)
    if args.smoke:
        return 0
    # The logs are not committed yet; commit them, then check again without --uncommitted.
    check = subprocess.run(["python3", "-I", str(ROOT / "tools" / "verify_evidence.py"), "--counted-mp",
                            str(manifest_path), "--uncommitted"], capture_output=True, text=True)
    print(f"verify_evidence --counted-mp: rc={check.returncode}\n{check.stdout.strip()}")
    return check.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
