#!/usr/bin/env python3
"""The aged group's ability drop, red then green, on the QNX guest.

ability_probe runs as the one member a fresh warpd admits, as root, under
warp-run with one thread (tests/guest/ability_run.sh). It makes one call the
aged copy needs (clock_nanosleep through warpd, exact to the nanosecond in
virtual time) and two it must never make (resmgr_attach on a second clock
path, also after asking procmgr_ability for PATHSPACE back; raising its
one-thread limit).

  red    warp-run without --drop-abilities: plain root, both calls succeed,
         the probe exits 1
  green  warp-run --drop-abilities: both calls fail with EPERM, warp-run says
         so before exec, the allowed call still works, the probe exits 0

Binaries must come from engine/build.py at the commit checked out now
(build-qnx/build-record.json). Evidence goes to evidence/ability/<run_id>/:
red.txt, green.txt and result.json (code_sha, binary hashes, guest uname,
each check).

Usage: python3 -I tests/guest/ability.py
Exit status: 0 when red is red and green is green, 1 otherwise, 2 when the
run could not be set up.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from engine.run_counted import build_record_problem, git, guest  # noqa: E402

D = "/tmp/ln-ability"
BINARIES = {
    "warpd": "build-qnx/engine/warpd",
    "warp-run": "build-qnx/engine/warp-run",
    "libwarp.so": "build-qnx/libwarp/libwarp.so",
    "ability_probe": "build-qnx/tests/ability_probe",
}
SCRIPT = "tests/guest/ability_run.sh"
EVIDENCE = ROOT / "evidence" / "ability"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def status(text: str) -> tuple[int | None, int | None]:
    m = re.findall(r"^ability-status probe=(\d+) warpd=(\d+) mode=\w+$", text, re.M)
    return (int(m[0][0]), int(m[0][1])) if len(m) == 1 else (None, None)


def checks(red: str, green: str) -> list[tuple[str, bool]]:
    rp, rw = status(red)
    gp, gw = status(green)
    return [
        ("red: without the drop the probe ran as root", "ability_probe: uid 0 euid 0" in red),
        ("red: the allowed wait worked", "allowed  clock_nanosleep through warpd: worked" in red),
        ("red: without the drop, resmgr_attach on a second clock path worked",
         f"denied   resmgr_attach /dev/warp-impostor: NOT REFUSED (it worked)" in red),
        ("red: without the drop, raising the thread limit worked",
         "denied   setrlimit(RLIMIT_NTHR) to 2: NOT REFUSED (it worked)" in red),
        ("red: the probe exited 1 and warpd 0", (rp, rw) == (1, 0)),
        ("green: the probe ran as root", "ability_probe: uid 0 euid 0" in green),
        ("green: warp-run dropped and locked the abilities and checked the effect before exec",
         "warp-run: abilities dropped and locked (uid 0): resmgr_attach /dev/warp-ability-probe refused with EPERM; "
         "raising the thread limit refused with EPERM" in green),
        ("green: the allowed wait still worked, exact in virtual time",
         "allowed  clock_nanosleep through warpd: worked (woke 60000000000 ns after it asked" in green),
        ("green: resmgr_attach on a second clock path refused with EPERM",
         "denied   resmgr_attach /dev/warp-impostor: refused with EPERM" in green),
        ("green: still refused with EPERM after asking for PATHSPACE back",
         "denied   resmgr_attach /dev/warp-impostor after that: refused with EPERM" in green),
        ("green: raising the thread limit refused with EPERM",
         "denied   setrlimit(RLIMIT_NTHR) to 2: refused with EPERM" in green),
        ("green: the probe exited 0 and warpd 0", (gp, gw) == (0, 0)),
    ]


def main() -> int:
    code_sha = git("rev-parse", "HEAD")
    record_path = ROOT / "build-qnx" / "build-record.json"
    record = json.loads(record_path.read_text()) if record_path.exists() else None
    hashes = {n: sha256(ROOT / r) for n, r in BINARIES.items() if (ROOT / r).exists()}
    problem = build_record_problem(record, code_sha, hashes, BINARIES)
    if problem:
        print(f"ability: {problem}", file=sys.stderr)
        return 2
    script = git("show", f"{code_sha}:{SCRIPT}").encode() + b"\n"
    upload = ROOT / ".private" / "ability-upload"
    upload.mkdir(parents=True, exist_ok=True)
    (upload / "ability_run.sh").write_bytes(script)
    if guest("run", "--", f"rm -rf {D}; mkdir -p {D}").returncode != 0:
        print("ability: could not make the guest folder", file=sys.stderr)
        return 2
    for name, rel in BINARIES.items():
        if guest("push", str(ROOT / rel), f"{D}/{name}", "--exec").returncode != 0:
            print(f"ability: push of {name} failed", file=sys.stderr)
            return 2
    if guest("push", str(upload / "ability_run.sh"), f"{D}/ability_run.sh", "--exec").returncode != 0:
        return 2
    uname = guest("run", "--", "uname -a").stdout.strip()
    out = {}
    for mode in ("keep", "drop"):
        res = guest("run", "--timeout", "120", "--", f"sudo -n sh {D}/ability_run.sh {D} {mode}", timeout=120)
        out[mode] = res.stdout
    started = datetime.now(timezone.utc).replace(microsecond=0)
    run_id = f"ability-{started.strftime('%Y%m%dT%H%M%SZ')}"
    folder = EVIDENCE / run_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "red.txt").write_text(out["keep"] + "\n")
    (folder / "green.txt").write_text(out["drop"] + "\n")
    results = checks(out["keep"], out["drop"])
    rc = 0 if all(ok for _, ok in results) else 1
    (folder / "result.json").write_text(json.dumps({
        "run_id": run_id, "code_sha": code_sha, "guest_uname": uname, "binary_sha256": hashes,
        "script_sha256": hashlib.sha256(script).hexdigest(),
        "red": "warp-run without --drop-abilities (red.txt)", "green": "warp-run --drop-abilities (green.txt)",
        "checks": [{"name": n, "pass": ok} for n, ok in results], "rc": rc,
    }, indent=1, sort_keys=True) + "\n")
    for name, ok in results:
        print(f"{'PASS' if ok else 'FAIL'} {name}")
    print(f"evidence: {folder.relative_to(ROOT).as_posix()} rc={rc}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
