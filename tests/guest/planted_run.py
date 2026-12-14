"""Shared driver for the planted on-target tests: run one program as the only
member of a fresh warpd with an event log, pull the log into evidence/planted/,
and record the run in evidence/planted/runs.json.

The header's code_sha names the commit checked out when the run started. The
runs.json record adds the SHA-256 of every binary pushed to the guest, so a
run made with an older warpd (a red run before a fix, say) names the exact
binary that ran. Used by reserved_kinds.py and uncovered.py.
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from engine.run_counted import git, guest, qemu_command  # noqa: E402

ENGINE = {
    "warpd": "build-qnx/engine/warpd",
    "warp-run": "build-qnx/engine/warp-run",
    "libwarp.so": "build-qnx/libwarp/libwarp.so",
}
MANIFEST = ROOT / "evidence" / "planted" / "runs.json"


@dataclass
class Planted:
    log: Path
    stdout: str
    run_id: str
    code_sha: str
    binaries: dict[str, str]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_planted(program: str, scenario: str, timeout: float = 120, warpd: Path | None = None, *,
                warpd_args: str = "", admit: str = "", prog_args: str = "", extra: str = "",
                also: tuple[str, ...] = (), launch: str = "", out_dir: Path | None = None,
                lib: Path | None = None, pre: str = "") -> Planted:
    """Push the engine and build-qnx/tests/<program>, run it, pull the log.

    warpd, when given, replaces build-qnx/engine/warpd for this run. The member
    starts from a launcher subshell; admit names a warpd admission option
    (--admit-only, or --admit-from on older builds) given the launcher pid.
    extra is shell run once /dev/warp exists, while the member runs; also names
    more build-qnx/tests programs to push; launch adds warp-run options (for
    example --one-thread). out_dir replaces evidence/planted/ for the log. lib,
    when given, replaces build-qnx/libwarp/libwarp.so for this run (a planted
    library; the record names its SHA-256 under libwarp.so). pre, when given,
    is a command the launcher execs first, which execs warp-run in its turn
    (for example tests/guest/admit_exec.c --chain N --).
    """
    pushes = {name: ROOT / rel for name, rel in ENGINE.items()}
    pushes[program] = ROOT / "build-qnx" / "tests" / program
    for name in also:
        pushes[name] = ROOT / "build-qnx" / "tests" / name
    if warpd is not None:
        pushes["warpd"] = warpd
    if lib is not None:
        pushes["libwarp.so"] = lib
    binaries = {name: sha256(path) for name, path in pushes.items()}
    if guest("run", "--timeout", "30", "--", "mkdir -p /tmp/ln").returncode != 0:
        raise SystemExit("planted: could not make /tmp/ln on the guest")
    for name, path in pushes.items():
        if guest("push", str(path), f"/tmp/ln/{name}", "--exec").returncode != 0:
            raise SystemExit(f"planted: push of {name} failed")
    started = datetime.now(timezone.utc).replace(microsecond=0)
    run_id = f"{scenario}-{started.strftime('%Y%m%dT%H%M%SZ')}"
    u = guest("run", "--timeout", "30", "--", "uname -a")
    uname = u.stdout.strip().splitlines()[-1] if u.returncode == 0 and u.stdout.strip() else ""
    if not uname.startswith("QNX "):
        raise SystemExit("planted: could not read the guest uname")
    code_sha = git("rev-parse", "HEAD")
    header = {
        "type": "header", "format": "longnight-evidence/1", "run_id": run_id, "case": "none",
        "scenario": scenario, "seed": 0, "code_sha": code_sha,
        "guest_uname": uname, "qemu_cmd": qemu_command(),
        "prereg_sha": git("log", "-1", "--format=%H", "--", "docs/PREREG.md"),
        "started_utc": started.isoformat().replace("+00:00", "Z"),
    }
    with tempfile.TemporaryDirectory() as tmp:
        hdr = Path(tmp) / "h.json"
        hdr.write_text(json.dumps(header, sort_keys=True, separators=(",", ":")) + "\n")
        if guest("push", str(hdr), f"/tmp/ln/{run_id}.hdr").returncode != 0:
            raise SystemExit("planted: header push failed")
    log_remote = f"/tmp/ln/{run_id}.jsonl"
    wait_dev = "i=0; while [ ! -e /dev/warp ] && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done"
    admit_arg = f"{admit} $L" if admit else ""
    cmd = (f"if [ -e /dev/warp ]; then echo 'planted: /dev/warp busy'; exit 90; fi; "
           f"( {wait_dev}; exec {pre}/tmp/ln/warp-run --lib /tmp/ln/libwarp.so --member 0 --events {launch} -- "
           f"/tmp/ln/{program} {prog_args} ) & L=$!; "
           f"sudo -n /tmp/ln/warpd --runmask 8 {admit_arg} {warpd_args} --log {log_remote} "
           f"--header /tmp/ln/{run_id}.hdr --exit-when-empty 2>/tmp/ln/{run_id}.err & W=$!; "
           f"{wait_dev}; {extra} "
           f"wait $L; echo \"member exit $?\"; wait $W; echo \"warpd exit $?\"")
    res = guest("run", "--timeout", str(int(timeout)), "--", cmd, timeout=timeout)
    if res.returncode:
        raise SystemExit(f"planted: guest command failed with exit {res.returncode}")
    out = (out_dir or ROOT / "evidence" / "planted") / f"{run_id}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    if guest("pull", log_remote, str(out)).returncode != 0 or out.stat().st_size == 0:
        raise SystemExit("planted: could not pull the log")
    err = ROOT / ".private" / "planted" / f"{run_id}.err"
    err.parent.mkdir(parents=True, exist_ok=True)
    guest("pull", f"/tmp/ln/{run_id}.err", str(err))
    return Planted(out, res.stdout, run_id, code_sha, binaries)


def finish(p: Planted, test: str, label: str, checks: list[tuple[str, bool]], manifest_path: Path | None = None) -> int:
    """Print the checks, append the run to evidence/planted/runs.json (or manifest_path), return the exit code."""
    for name, ok in checks:
        print(f"{'PASS' if ok else 'FAIL'} {name}")
    rc = 0 if checks and all(ok for _, ok in checks) else 1
    path = manifest_path or MANIFEST
    manifest = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"runs": []}
    manifest["runs"].append({
        "run_id": p.run_id, "test": test, "label": label, "code_sha": p.code_sha,
        "binary_sha256": p.binaries, "log": p.log.relative_to(ROOT).as_posix(),
        "checks": [{"name": name, "pass": ok} for name, ok in checks], "rc": rc,
    })
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"log: {p.log.relative_to(ROOT).as_posix()} rc={rc}")
    return rc
