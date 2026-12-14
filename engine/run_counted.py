#!/usr/bin/env python3
"""Run the counted runs of docs/PREREG.md on the Long Night QNX guest.

For each run: write a longnight-evidence/1 header (run id, case, scenario,
seed, code SHA, guest uname, QEMU command, PREREG SHA, start time), push it,
start a fresh warpd and ventd through engine/guest/run1.sh, pull warpd's log
into <out>/<case>/ (default evidence/counted-3/), and check it with
tools/verify_evidence.py. Every run is kept, whatever its outcome; a log
without a result footer is closed here as VOID, with a void event that says
the runner wrote it.

Each batch of runs uses its own guest folder, /tmp/ln/batch-<commit>-<random>
(mkdir -m 700): the binaries and run1.sh are pushed there, pulled back and
re-hashed, their hashes written to SUMS in that folder, and every run starts
from there. run1.sh re-hashes the binaries against SUMS right before each
launch and prints "run1-hashes <folder> ok"; a run without that line is VOID.

Each run gets a receipt in <out>/runs.json (format longnight-receipt/3): the
SHA-256 of the whole pulled log, the run id, case, code SHA, guest uname,
the hashes of the binaries pushed and the warpd and ventd exit statuses. After the runs,
tools/verify_evidence.py --counted --runs <out>/runs.json checks each case.
evidence/counted/ holds the first set, made before receipts, and
evidence/counted-2/ the second, with format 1 receipts; this script refuses
to add to either. The binaries must come from a full engine/build.py at the
pinned commit with committed sources: build-qnx/build-record.json says so,
and --skip-build reuses them only when it does.

Real durations go to .private/timing/ only (QNX licence 4.6(i)).

Usage: python3 -I engine/run_counted.py [--case table|wrap|none ...] [--runs N] [--out DIR] [--skip-build] [--smoke]
       python3 -I engine/run_counted.py --forecast [--skip-build]   (the pre-registered on-target forecast)

--smoke writes to .private/smoke/ instead of evidence/ and allows uncommitted code;
smoke runs are never counted.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import posixpath
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from host.forecast import forecast_of_log  # noqa: E402  (tools/verify_evidence.py --forecast uses it too)
from host.refmodel import scenario  # noqa: E402
from tools.guest import effective_config  # noqa: E402
from tools.verify_evidence import (COUNTED_PERIOD_MS, EXPECTED_VENTD_EXIT, RECEIPT_FORMAT, launch_problem,  # noqa: E402
                                   WARPD_MEMBER, canonical_event, counted_ventd_argv, read_run)

RUNDEF = ROOT / "scenarios" / "runs" / "counted.json"
FORECAST_PLAN = ROOT / "scenarios" / "runs" / "forecast.json"
GUEST_DIR = "/tmp/ln"
BINARIES = {
    "warpd": "build-qnx/engine/warpd",
    "warp-run": "build-qnx/engine/warp-run",
    "libwarp.so": "build-qnx/libwarp/libwarp.so",
    "ventd": "build-qnx/ventd/ventd",
}
SCRIPT = "engine/guest/run1.sh"
CODE_PATHS = ["engine", "libwarp", "ventd", "scenarios", "host", "tools", "docs/PREREG.md"]


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def guest(*args: str, timeout: float = 600) -> subprocess.CompletedProcess:
    return subprocess.run(["python3", "-I", str(ROOT / "tools" / "guest.py"), *args],
                          capture_output=True, text=True, timeout=timeout + 60, env={**os.environ, **guest_env()})


@cache
def guest_env() -> dict[str, str]:
    """Keep the same guest for every command and receipt in this process."""
    return effective_config()


def qemu_command() -> str:
    """The running guest's QEMU command line, as run from its own directory."""
    run_dir = Path(guest_env()["QNX_GUEST_SOCK"]).parent
    pid = (run_dir / "qemu.pid").read_text().strip()
    cmd = subprocess.run(["ps", "-o", "command=", "-p", pid], capture_output=True, text=True, check=True).stdout.strip()
    argv = shlex.split(cmd)
    if not argv or "qemu-system" not in argv[0]:
        raise SystemExit(f"run_counted: pid {pid} is not a QEMU process")
    argv[0] = Path(argv[0]).name
    out = shlex.join(argv)
    if "/Users/" in out or "/home/" in out:
        raise SystemExit("run_counted: the QEMU command holds an absolute home path; refusing to publish it")
    return out


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def close_as_void(log: Path, reason: str) -> None:
    """Append a runner-written void event and a VOID footer to a log warpd did not finish."""
    lines = log.read_text(encoding="utf-8").splitlines()
    events = [json.loads(line) for line in lines[1:] if line.strip()]
    seq = events[-1]["seq"] + 1 if events else 0
    vns = events[-1]["vns"] if events else 0
    events.append({"type": "event", "seq": seq, "vns": vns, "member": WARPD_MEMBER, "tid": 0, "kind": "void",
                   "detail": {"reason": reason, "written_by": "engine/run_counted.py"}})
    digest = hashlib.sha256(b"\n".join(canonical_event(e) for e in events)).hexdigest()
    footer = {"type": "result", "outcome": "VOID", "failure_vns": None, "events": len(events),
              "normalized_sha256": digest}
    with log.open("a", encoding="utf-8") as f:
        f.write(canonical_event(events[-1]).decode() + "\n")
        f.write(json.dumps(footer, sort_keys=True, separators=(",", ":")) + "\n")


def save_manifest(path: Path, manifest: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    temp.replace(path)


def start_attempt(path: Path, manifest: dict, case: str, index: int, label: str | None = None) -> tuple[str, datetime]:
    started = datetime.now(timezone.utc).replace(microsecond=0)
    run_id = f"{label or case}-{index}-{started.strftime('%Y%m%dT%H%M%SZ')}"
    if any(r["run_id"] == run_id for r in manifest["runs"]):
        run_id += "-" + secrets.token_hex(4)
    manifest["runs"].append({"run_id": run_id, "case": case, "outcome": "STARTED"})
    save_manifest(path, manifest)
    return run_id, started


def pull_footer(transfer, remote: str, log: Path, private: Path, note: str) -> dict | None:
    """Keep a failed or truncated transfer outside the evidence folder."""
    partial = private / f"{log.stem}.partial.jsonl"
    try:
        if transfer("pull", remote, str(partial)).returncode != 0:
            return None
        lines = partial.read_bytes().splitlines(keepends=True)
        if not lines or json.loads(lines[0]).get("type") != "header":
            return None
        footer = json.loads(lines[-1])
        if footer.get("type") != "result":
            if not lines[-1].endswith(b"\n"):
                return None
            close_as_void(partial, note or "warpd exited without a result footer")
            footer = json.loads(partial.read_bytes().splitlines()[-1])
        if not {"failure_vns", "outcome", "events", "normalized_sha256"} <= footer.keys():
            return None
        if footer["failure_vns"] is not None and type(footer["failure_vns"]) is not int:
            return None
        if not isinstance(footer["normalized_sha256"], str):
            return None
        partial.replace(log)
        return footer
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired):
        return None


def stage_binaries(root: Path, stage: Path, paths: dict[str, str]) -> dict[str, str]:
    """Keep the validated bytes for the upload, even if another build starts."""
    hashes = {}
    for name, rel in paths.items():
        target = stage / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / rel, target)
        hashes[name] = sha256(target)
    return hashes


def build_record_problem(record: dict | None, code_sha: str, binaries: dict[str, str],
                         expected: dict[str, str] | None = None) -> str | None:
    """Why the binaries in build-qnx/ cannot back a run at code_sha, or None.

    binaries maps a name to the SHA-256 of the file now on disk; expected maps
    the same names to their build-qnx/ paths (default: the counted-run set).
    """
    if not isinstance(record, dict):
        return "no build-qnx/build-record.json; run engine/build.py with no arguments"
    if record.get("source_sha") != code_sha:
        return f"the binaries were built from {record.get('source_sha')}, not {code_sha}"
    if record.get("sources_dirty") is not False:
        return "the binaries were built from sources with uncommitted changes"
    artifacts = record.get("artifacts") or {}
    for name, rel in (BINARIES if expected is None else expected).items():
        if binaries.get(name) is None or artifacts.get(rel) != binaries.get(name):
            return f"{rel} differs from the file the build recorded"
    return None


def runner_verdict(case: str, remote_log: str, stdout: str, guest_rc: int, outcome: str, verify_rc: int,
                   note: str = "", smoke: bool = False, *, members: set | frozenset, member_tids: set | frozenset) -> dict:
    """Decide whether one run counts, from run1.sh's status line and the pulled log.

    COUNTED needs exactly one line saying run1.sh re-hashed the binaries in
    the run's own batch folder, exactly one status line for this run's log, the guest
    command's exit 0, warpd exit 0, the ventd exit the case requires, a log
    that verifies and is not VOID, a counted (not smoke) run, and a log whose
    member events all come from member 0, thread 0. Quiescence is proven for
    one single-thread member only (docs/ASSUMPTIONS.md), so a counted run with
    a second member or thread is refused here, not only by the final check.
    """
    lines = re.findall(rf"^run1-status {re.escape(remote_log)} ventd=(\d+) warpd=(\d+)$", stdout, re.M)
    batch = posixpath.dirname(remote_log)
    warpd_launch = re.findall(r"^run1-launch warpd (.*)$", stdout, re.M)
    warp_run_launch = re.findall(r"^run1-launch warp-run (.*)$", stdout, re.M)
    warpd_argv = warpd_launch[0].split() if len(warpd_launch) == 1 else None
    warp_run_argv = warp_run_launch[0].split() if len(warp_run_launch) == 1 else None
    selftest = "passed" if re.search(r"^warpd: reader self-test passed", stdout, re.M) else "missing"
    launch = (f"{len(warpd_launch)} warpd launch lines, want 1" if len(warpd_launch) != 1 else
              f"{len(warp_run_launch)} warp-run launch lines, want 1" if len(warp_run_launch) != 1 else
              launch_problem(warpd_argv, warp_run_argv, selftest) or
              ("" if warp_run_argv[1] == f"{batch}/libwarp.so" else
               f"warp-run --lib {warp_run_argv[1]} is not this batch's library"))
    hashed = re.findall(rf"^run1-hashes {re.escape(batch)} ok$", stdout, re.M)
    ventd_exit, warpd_exit = (int(lines[0][0]), int(lines[0][1])) if len(lines) == 1 else (None, None)
    why = [w for w in (
        note,
        f"{len(lines)} status lines for this run, want 1" if len(lines) != 1 else "",
        f"{len(hashed)} binary re-hash lines for {batch}, want 1" if len(hashed) != 1 else "",
        f"guest command exit {guest_rc}, want 0" if guest_rc != 0 else "",
        f"warpd exit {warpd_exit}, want 0" if warpd_exit != 0 else "",
        f"ventd exit {ventd_exit}, want {EXPECTED_VENTD_EXIT[case]}" if ventd_exit != EXPECTED_VENTD_EXIT[case] else "",
        "the log is VOID" if outcome == "VOID" else "",
        f"wrong outcome for {case}: {outcome}"
        if outcome != ("NO_FAILURE" if case == "none" else "FAIL_DETECTED") else "",
        f"member slots {sorted(members)} in the log; a counted run has one member, slot 0"
        if not set(members) <= {0} else "",
        f"member thread indexes {sorted(member_tids)} in the log; a counted member has one thread"
        if not set(member_tids) <= {0} else "",
        f"the log does not verify (rc {verify_rc})" if verify_rc != 0 else "",
        launch,
    ) if w]
    verdict = "VOID" if why else ("SMOKE" if smoke else "COUNTED")
    return {"ventd_exit": ventd_exit, "warpd_exit": warpd_exit, "guest_rc": guest_rc,
            "warpd_argv": warpd_argv, "warp_run_argv": warp_run_argv, "warpd_selftest": selftest,
            "runner_verdict": verdict, "runner_note": "; ".join(why)}



def one_run(case: str, spec: dict, ventd_argv: list[str], run_id: str, started: datetime, uname: str, qemu_cmd: str,
            out_root: Path, smoke: bool, code_sha: str, batch: str, seed: int | None = None,
            label: str | None = None) -> dict:
    sc = scenario(spec["scenario"])
    header = {
        "type": "header", "format": "longnight-evidence/1", "run_id": run_id, "case": case,
        "scenario": spec["scenario"], "seed": sc.get("default_seed", 0) if seed is None else seed,
        "code_sha": code_sha,
        "guest_uname": uname, "qemu_cmd": qemu_cmd,
        "prereg_sha": git("log", "-1", "--format=%H", "--", "docs/PREREG.md"),
        "started_utc": started.isoformat().replace("+00:00", "Z"),
    }
    tmp = ROOT / ".private" / "runs"
    tmp.mkdir(parents=True, exist_ok=True)
    hdr_local = tmp / f"{run_id}.hdr"
    hdr_local.write_text(json.dumps(header, sort_keys=True, separators=(",", ":")) + "\n")
    remote_log, remote_hdr = f"{batch}/{run_id}.jsonl", f"{batch}/{run_id}.hdr"
    if guest("push", str(hdr_local), remote_hdr).returncode != 0:
        raise SystemExit(f"run_counted: could not push the header for {run_id}")
    # The whole ventd command line comes from counted_ventd_argv: --defect and
    # --period-ms once each, then only the case's own extra options.
    command = shlex.join([f"{batch}/run1.sh", batch, remote_log, remote_hdr, "--", *ventd_argv])
    t0 = time.monotonic()
    res = guest("run", "--timeout", "3600", "--", command, timeout=3600)
    real_s = time.monotonic() - t0
    note = ""
    if res.returncode == 124:
        note = "guest command timed out; warpd stopped with SIGTERM"
        guest("run", "--timeout", "30", "--", "sudo -n slay -f warpd; sleep 2")
    out_dir = out_root / (label or case)
    out_dir.mkdir(parents=True, exist_ok=True)
    log = out_dir / f"{run_id}.jsonl"
    footer = pull_footer(guest, remote_log, log, tmp, note)
    if footer is None:
        why = "no complete log received"
        return {"run_id": run_id, "case": case, "log": log.relative_to(ROOT).as_posix(),
                "outcome": "NO_LOG", "guest_uname": uname, "guest_rc": res.returncode,
                "qemu_cmd_sha256": hashlib.sha256(qemu_cmd.encode()).hexdigest(),
                "runner_verdict": "VOID", "runner_note": "; ".join(filter(None, [note, why])),
                "verify": why, "failure_day": None, "ventd_exit": None, "normalized_sha256": ""}
    (ROOT / ".private" / "timing").mkdir(parents=True, exist_ok=True)
    (ROOT / ".private" / "timing" / f"{run_id}.txt").write_text(
        f"real_s={real_s:.1f}\nguest_rc={res.returncode}\n{res.stdout}\n{res.stderr}\n")
    verify = subprocess.run(["python3", "-I", str(ROOT / "tools" / "verify_evidence.py"), str(log)],
                            capture_output=True, text=True)
    try:
        run = read_run(log)
        if run.case != case or run.run_id != run_id:
            note = note or "log for another case or run"
        members, member_tids = run.members, run.member_tids
    except (OSError, ValueError) as error:
        note = "; ".join(filter(None, [note, f"log unreadable: {error}"]))
        members, member_tids = frozenset({-1}), frozenset()
    status = runner_verdict(case, remote_log, res.stdout, res.returncode, footer["outcome"], verify.returncode,
                            note, smoke, members=members, member_tids=member_tids)
    return {
        "run_id": run_id, "case": case, "log": log.relative_to(ROOT).as_posix(),
        "outcome": footer["outcome"], "failure_vns": footer["failure_vns"],
        "failure_day": None if footer["failure_vns"] is None else round(footer["failure_vns"] / 86_400e9, 6),
        "events": footer["events"], "normalized_sha256": footer["normalized_sha256"],
        "log_sha256": sha256(log), "guest_uname": uname, "ventd_argv": ventd_argv,
        "qemu_cmd_sha256": hashlib.sha256(qemu_cmd.encode()).hexdigest(),
        **status,
        # The case line, not the closing verdict line, says what was checked.
        "verify": next((line for line in verify.stdout.splitlines() if line.startswith(f"{case} ")),
                       verify.stdout.strip() or verify.stderr.strip()),
        "verify_rc": verify.returncode,
    }


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--case", action="append", choices=["table", "wrap", "none"])
    ap.add_argument("--runs", type=int)
    ap.add_argument("--out", default="evidence/counted-3", help="output folder under the repo (default %(default)s)")
    ap.add_argument("--skip-build", action="store_true")
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--forecast", action="store_true",
                    help="run the on-target forecast seeds of scenarios/runs/forecast.json "
                         "into evidence/forecast-on-target/ instead of the counted cases")
    args = ap.parse_args(argv)
    if args.runs is not None and args.runs < 1:
        ap.error("--runs must be positive")
    if args.forecast and args.out == ap.get_default("out"):
        args.out = "evidence/forecast-on-target"
    rundef = json.loads(RUNDEF.read_text(encoding="utf-8"))
    cases = args.case or list(rundef["cases"])
    runs = args.runs or rundef["runs_per_case"]

    dirty = git("status", "--porcelain", "--", *CODE_PATHS)
    if dirty and not args.smoke:
        print(f"run_counted: code paths have uncommitted changes; commit first so code_sha is true:\n{dirty}")
        return 2
    code_sha = git("rev-parse", "HEAD")  # pinned once; every header and receipt names this commit
    if not args.skip_build:
        build = ["python3", "-I", str(ROOT / "engine" / "build.py")]
        if args.smoke:
            build.append("--worktree")
        if subprocess.run(build).returncode != 0:
            return 2
    with tempfile.TemporaryDirectory() as folder:
        return run_batch(args, rundef, cases, runs, code_sha, Path(folder))


def run_batch(args, rundef, cases, runs, code_sha, stage: Path) -> int:
    try:
        binaries = stage_binaries(ROOT, stage, BINARIES)
    except OSError as error:
        print(f"Could not stage binaries: {error}")
        return 2
    record = ROOT / "build-qnx" / "build-record.json"
    problem = build_record_problem(json.loads(record.read_text()) if record.exists() else None, code_sha,
                                   binaries, BINARIES)
    if problem and not args.smoke:
        print(f"run_counted: {problem}")
        return 2
    # A private folder for this batch: nothing else on the guest writes there.
    batch = f"{GUEST_DIR}/batch-{code_sha[:12]}-{secrets.token_hex(6)}"
    if guest("run", "--timeout", "30", "--", f"mkdir -p {GUEST_DIR} && mkdir -m 700 {batch}").returncode != 0:
        print(f"run_counted: could not make the batch folder {batch}")
        return 2
    for name, rel in BINARIES.items():
        if guest("push", str(stage / rel), f"{batch}/{name}", "--exec").returncode != 0:
            print(f"run_counted: push of {name} failed")
            return 2
    if guest("push", str(ROOT / SCRIPT), f"{batch}/run1.sh", "--exec").returncode != 0:
        return 2
    u = guest("run", "--timeout", "30", "--", "uname -a")
    uname = u.stdout.strip().splitlines()[-1] if u.returncode == 0 and u.stdout.strip() else ""
    if not uname.startswith("QNX "):
        print("run_counted: could not read the guest uname")
        return 2
    qemu_cmd = qemu_command()
    back = stage / "pulled-back"
    back.mkdir(parents=True, exist_ok=True)
    for name in BINARIES:
        copy = back / name
        if guest("pull", f"{batch}/{name}", str(copy)).returncode != 0 or sha256(copy) != binaries[name]:
            print(f"run_counted: {name} on the guest does not match the binary pushed")
            return 2
    sums = back / "SUMS"
    sums.write_text("".join(f"{binaries[name]} {name}\n" for name in BINARIES))
    if guest("push", str(sums), f"{batch}/SUMS").returncode != 0:
        print("run_counted: push of SUMS failed")
        return 2
    print(f"run_counted: batch folder {batch}", flush=True)

    out_root = ROOT / ".private" / "smoke" / "receipts" if args.smoke else (ROOT / args.out).resolve()
    if not args.smoke and not out_root.is_relative_to(ROOT / "evidence"):
        print("run_counted: --out must be a folder under evidence/")
        return 2
    manifest_path = out_root / "runs.json"
    manifest = (json.loads(manifest_path.read_text()) if manifest_path.exists() else
                {"format": RECEIPT_FORMAT,
                 "about": "One receipt per counted run, written by engine/run_counted.py; "
                          "check with tools/verify_evidence.py --counted --runs this-file <logs>.",
                 "runs": []})
    if manifest.get("format") != RECEIPT_FORMAT:
        print(f"run_counted: {manifest_path.relative_to(ROOT)} predates receipts; write a new set with --out")
        return 2
    period_ms = rundef["profile"]["period_ms"]
    if period_ms != COUNTED_PERIOD_MS and not args.smoke:
        print(f"run_counted: profile period {period_ms} ms is not the preregistered {COUNTED_PERIOD_MS} ms")
        return 2
    if args.forecast:
        return forecast_runs(rundef, uname, qemu_cmd, out_root, args.smoke, code_sha, batch, binaries,
                             manifest, manifest_path)
    smoke_ok = True
    for case in cases:
        spec = rundef["cases"][case]
        try:
            ventd_argv = counted_ventd_argv(case, rundef)
        except ValueError as error:
            print(f"run_counted: {error}")
            return 2
        for i in range(1, runs + 1):
            run_id, started = start_attempt(manifest_path, manifest, case, i)
            rec = one_run(case, spec, ventd_argv, run_id, started, uname, qemu_cmd, out_root,
                          args.smoke, code_sha, batch)
            rec["code_sha"] = code_sha
            rec["binary_sha256"] = binaries
            rec["profile"] = rundef["profile"]["name"]
            rec["period_ms"] = period_ms
            manifest["runs"][-1] = rec
            save_manifest(manifest_path, manifest)
            if args.smoke and rec["runner_verdict"] != "SMOKE":
                smoke_ok = False
            if git("rev-parse", "HEAD") != code_sha:
                print("run_counted: HEAD moved during the runs; stopping (commit nothing while runs are going)")
                return 2
            print(f"{rec['run_id']}: {rec['outcome']} day={rec['failure_day']} hash={rec['normalized_sha256'][:16]} "
                  f"ventd_exit={rec['ventd_exit']} verify: {rec['verify']}", flush=True)
    if args.smoke:
        return int(not smoke_ok)
    rc = 0
    for case in cases:
        logs = [str(ROOT / r["log"]) for r in manifest["runs"] if r["case"] == case and r.get("log")]
        check = subprocess.run(["python3", "-I", str(ROOT / "tools" / "verify_evidence.py"), "--counted",
                                "--runs", str(manifest_path), *logs], capture_output=True, text=True)
        print(f"verify_evidence --counted --runs ({case}): rc={check.returncode}\n{check.stdout.strip()}")
        rc |= check.returncode
    return 1 if rc else 0


def forecast_runs(rundef: dict, uname: str, qemu_cmd: str, out_root: Path, smoke: bool, code_sha: str,
                  batch: str, binaries: dict, manifest: dict, manifest_path: Path) -> int:
    """The pre-registered on-target forecast (docs/PREREG.md, scenarios/runs/forecast.json).

    One run per seed, launched exactly like a counted run but with ventd's
    ward-seeded mode (--seed). Each log must verify (its events equal the host
    model's for that seed); then host/forecast.py runs on the log's own table
    samples up to the cutoff day. Pass: every run clean and verified, and
    every failure day inside its interval.
    """
    plan = json.loads(FORECAST_PLAN.read_text(encoding="utf-8"))
    period_ms = rundef["profile"]["period_ms"]
    base = counted_ventd_argv(plan["case"], rundef)
    hits = 0
    for i, seed in enumerate(plan["seeds"], 1):
        ventd_argv = [*base, "--seed", str(seed)]
        run_id, started = start_attempt(manifest_path, manifest, plan["case"], i, "ward")
        rec = one_run(plan["case"], {"scenario": plan["scenario"]}, ventd_argv, run_id, started,
                      uname, qemu_cmd, out_root, smoke, code_sha, batch, seed=seed, label="ward")
        clean = rec["runner_verdict"] == ("SMOKE" if smoke else "COUNTED") and rec["verify_rc"] == 0
        rec.update(code_sha=code_sha, binary_sha256=binaries, profile=rundef["profile"]["name"],
                   period_ms=period_ms, run_kind="forecast", seed=seed,
                   forecast=forecast_of_log(ROOT / rec["log"], seed, plan["cutoff_day"], plan["resamples"])
                   if clean else None)
        hit = clean and rec["forecast"]["hit"]
        hits += hit
        manifest["runs"][-1] = rec
        save_manifest(manifest_path, manifest)
        if git("rev-parse", "HEAD") != code_sha:
            print("run_counted: HEAD moved during the runs; stopping (commit nothing while runs are going)")
            return 2
        f = rec["forecast"] or {}
        print(f"{rec['run_id']}: seed {seed} {rec['outcome']} day={rec['failure_day']} "
              f"interval=[{f.get('low')}, {f.get('high')}] {'HIT' if hit else 'MISS'} "
              f"verdict={rec['runner_verdict']} verify: {rec['verify']}", flush=True)
    n = len(plan["seeds"])
    print(f"forecast: {hits} of {n} failure days inside their interval: {'PASS' if hits == n else 'FAIL'} "
          "(interval uncalibrated)")
    return 0 if hits == n else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
