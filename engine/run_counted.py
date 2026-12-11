#!/usr/bin/env python3
"""Run the counted runs of docs/PREREG.md on the Long Night QNX guest.

For each run: write a longnight-evidence/1 header (run id, case, scenario,
seed, code SHA, guest uname, QEMU command, PREREG SHA, start time), push it,
start a fresh warpd and ventd through engine/guest/run1.sh, pull warpd's log
into evidence/counted/<case>/, and check it with tools/verify_evidence.py.
Every run is kept, whatever its outcome; a log without a result footer is
closed here as VOID, with a void event that says the runner wrote it.

Real durations go to .private/timing/ only (QNX licence 4.6(i)).

Usage: python3 -I engine/run_counted.py [--case table|wrap|none ...] [--runs N] [--skip-build] [--smoke]

--smoke writes to .private/smoke/ instead of evidence/ and allows uncommitted code;
smoke runs are never counted.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from host.refmodel import scenario  # noqa: E402
from tools.verify_evidence import WARPD_MEMBER, canonical_event  # noqa: E402

RUNDEF = ROOT / "scenarios" / "runs" / "counted.json"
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
                          capture_output=True, text=True, timeout=timeout + 60)


def guest_env() -> dict[str, str]:
    env = {}
    for line in (ROOT / ".private" / "guest.env").read_text().splitlines():
        m = re.match(r'^\s*(?:export\s+)?(QNX_GUEST_[A-Z_]+)="?([^"]*)"?\s*$', line)
        if m:
            env[m.group(1)] = m.group(2)
    return env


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


def has_footer(log: Path) -> bool:
    lines = log.read_text(encoding="utf-8").splitlines()
    return len(lines) > 1 and json.loads(lines[-1]).get("type") == "result"


def one_run(case: str, spec: dict, period_ms: int, index: int, uname: str, qemu_cmd: str, out_root: Path) -> dict:
    started = datetime.now(timezone.utc).replace(microsecond=0)
    run_id = f"{case}-{index}-{started.strftime('%Y%m%dT%H%M%SZ')}"
    sc = scenario(spec["scenario"])
    header = {
        "type": "header", "format": "longnight-evidence/1", "run_id": run_id, "case": case,
        "scenario": spec["scenario"], "seed": sc.get("default_seed", 0), "code_sha": git("rev-parse", "HEAD"),
        "guest_uname": uname, "qemu_cmd": qemu_cmd,
        "prereg_sha": git("log", "-1", "--format=%H", "--", "docs/PREREG.md"),
        "started_utc": started.isoformat().replace("+00:00", "Z"),
    }
    tmp = ROOT / ".private" / "runs"
    tmp.mkdir(parents=True, exist_ok=True)
    hdr_local = tmp / f"{run_id}.hdr"
    hdr_local.write_text(json.dumps(header, sort_keys=True, separators=(",", ":")) + "\n")
    remote_log, remote_hdr = f"{GUEST_DIR}/{run_id}.jsonl", f"{GUEST_DIR}/{run_id}.hdr"
    if guest("push", str(hdr_local), remote_hdr).returncode != 0:
        raise SystemExit(f"run_counted: could not push the header for {run_id}")
    args = " ".join(shlex.quote(a) for a in spec["ventd_args"])
    command = f"{GUEST_DIR}/run1.sh {remote_log} {remote_hdr} {spec['defect']} {period_ms} {args}".strip()
    t0 = time.monotonic()
    res = guest("run", "--timeout", "3600", "--", command, timeout=3600)
    real_s = time.monotonic() - t0
    note = ""
    if res.returncode == 124:
        note = "guest command timed out; warpd stopped with SIGTERM"
        guest("run", "--timeout", "30", "--", "sudo -n slay -f warpd; sleep 2")
    out_dir = out_root / case
    out_dir.mkdir(parents=True, exist_ok=True)
    log = out_dir / f"{run_id}.jsonl"
    pulled = guest("pull", remote_log, str(log))
    if pulled.returncode != 0 or not log.exists():
        raise SystemExit(f"run_counted: could not pull the log for {run_id}; nothing was written")
    if not has_footer(log):
        close_as_void(log, note or "warpd exited without a result footer")
    (ROOT / ".private" / "timing").mkdir(parents=True, exist_ok=True)
    (ROOT / ".private" / "timing" / f"{run_id}.txt").write_text(
        f"real_s={real_s:.1f}\nguest_rc={res.returncode}\n{res.stdout}\n{res.stderr}\n")
    ventd_rc = re.search(r"ventd exit (\d+)", res.stdout)
    footer = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    verify = subprocess.run(["python3", "-I", str(ROOT / "tools" / "verify_evidence.py"), str(log)],
                            capture_output=True, text=True)
    return {
        "run_id": run_id, "case": case, "log": log.relative_to(ROOT).as_posix(),
        "outcome": footer["outcome"], "failure_vns": footer["failure_vns"],
        "failure_day": None if footer["failure_vns"] is None else round(footer["failure_vns"] / 86_400e9, 6),
        "events": footer["events"], "normalized_sha256": footer["normalized_sha256"],
        "ventd_exit": int(ventd_rc.group(1)) if ventd_rc else None,
        "verify": verify.stdout.strip().splitlines()[-1] if verify.stdout.strip() else verify.stderr.strip(),
        "verify_rc": verify.returncode,
    }


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--case", action="append", choices=["table", "wrap", "none"])
    ap.add_argument("--runs", type=int)
    ap.add_argument("--skip-build", action="store_true")
    ap.add_argument("--smoke", action="store_true")
    args = ap.parse_args(argv)
    rundef = json.loads(RUNDEF.read_text(encoding="utf-8"))
    cases = args.case or list(rundef["cases"])
    runs = args.runs or rundef["runs_per_case"]

    dirty = git("status", "--porcelain", "--", *CODE_PATHS)
    if dirty and not args.smoke:
        print(f"run_counted: code paths have uncommitted changes; commit first so code_sha is true:\n{dirty}")
        return 2
    if not args.skip_build:
        if subprocess.run(["python3", "-I", str(ROOT / "engine" / "build.py")]).returncode != 0:
            return 2
    for name, rel in BINARIES.items():
        if guest("push", str(ROOT / rel), f"{GUEST_DIR}/{name}", "--exec").returncode != 0:
            print(f"run_counted: push of {name} failed")
            return 2
    if guest("push", str(ROOT / SCRIPT), f"{GUEST_DIR}/run1.sh", "--exec").returncode != 0:
        return 2
    u = guest("run", "--timeout", "30", "--", "uname -a")
    uname = u.stdout.strip().splitlines()[-1] if u.returncode == 0 and u.stdout.strip() else ""
    if not uname.startswith("QNX "):
        print("run_counted: could not read the guest uname")
        return 2
    qemu_cmd = qemu_command()
    binaries = {name: sha256(ROOT / rel) for name, rel in BINARIES.items()}

    out_root = ROOT / ".private" / "smoke" if args.smoke else ROOT / "evidence" / "counted"
    manifest_path = out_root / "runs.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"runs": []}
    period_ms = rundef["profile"]["period_ms"]
    for case in cases:
        spec = rundef["cases"][case]
        for i in range(1, runs + 1):
            rec = one_run(case, spec, period_ms, i, uname, qemu_cmd, out_root)
            rec["code_sha"] = git("rev-parse", "HEAD")
            rec["binary_sha256"] = binaries
            rec["profile"] = rundef["profile"]["name"]
            rec["period_ms"] = period_ms
            manifest["runs"].append(rec)
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
            print(f"{rec['run_id']}: {rec['outcome']} day={rec['failure_day']} hash={rec['normalized_sha256'][:16]} "
                  f"ventd_exit={rec['ventd_exit']} verify: {rec['verify']}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
