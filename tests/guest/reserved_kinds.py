#!/usr/bin/env python3
"""Planted test: a program under test cannot change warpd's verdict.

Runs tests/guest/planted_reserved.c as the only member of a fresh warpd on the
Long Night guest. The program prints void, uncovered, result, header and out
lines, then two ordinary reads a day apart. Pass requires all of:
  - warpd logged every forged line as `out` under the member's slot, with the
    raw line as its text, and wrote no void or uncovered event;
  - the footer says NO_FAILURE and tools/verify_evidence.py reads the log as
    NO_FAILURE;
  - a copy of the log edited to put a `void` under the member's slot (hash
    recomputed, so only the slot rule can catch it) is rejected by the verifier.

The log is kept in evidence/planted/. Build and push first with
engine/build.py; this script pushes the four binaries it needs.
Usage: python3 -I tests/guest/reserved_kinds.py
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from engine.run_counted import git, guest, qemu_command  # noqa: E402
from tools.verify_evidence import WARPD_MEMBER, canonical_event, read_run  # noqa: E402

FORGED = [
    'void {"reason":"forged by the program under test"}',
    'uncovered {"state":"SEM"}',
    'result {"outcome":"NO_FAILURE"}',
    "header {}",
    'out {"text":"forged out"}',
]
PUSH = {
    "warpd": "build-qnx/engine/warpd",
    "warp-run": "build-qnx/engine/warp-run",
    "libwarp.so": "build-qnx/libwarp/libwarp.so",
    "planted_reserved": "build-qnx/tests/planted_reserved",
}


def main() -> int:
    for name, rel in PUSH.items():
        if guest("push", str(ROOT / rel), f"/tmp/ln/{name}", "--exec").returncode != 0:
            print(f"reserved_kinds: push of {name} failed")
            return 2
    started = datetime.now(timezone.utc).replace(microsecond=0)
    run_id = f"planted-reserved-{started.strftime('%Y%m%dT%H%M%SZ')}"
    uname = guest("run", "--timeout", "30", "--", "uname -a").stdout.strip().splitlines()[-1]
    header = {
        "type": "header", "format": "longnight-evidence/1", "run_id": run_id, "case": "none",
        "scenario": "planted-reserved-kinds", "seed": 0, "code_sha": git("rev-parse", "HEAD"),
        "guest_uname": uname, "qemu_cmd": qemu_command(),
        "prereg_sha": git("log", "-1", "--format=%H", "--", "docs/PREREG.md"),
        "started_utc": started.isoformat().replace("+00:00", "Z"),
    }
    with tempfile.TemporaryDirectory() as tmp:
        hdr = Path(tmp) / "h.json"
        hdr.write_text(json.dumps(header, sort_keys=True, separators=(",", ":")) + "\n")
        if guest("push", str(hdr), f"/tmp/ln/{run_id}.hdr").returncode != 0:
            return 2
    log_remote = f"/tmp/ln/{run_id}.jsonl"
    cmd = (f"sudo -n /tmp/ln/warpd --runmask 8 --log {log_remote} --header /tmp/ln/{run_id}.hdr --exit-when-empty "
           f"2>/tmp/ln/{run_id}.err & i=0; while [ ! -e /dev/warp ] && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done; "
           f"/tmp/ln/warp-run --lib /tmp/ln/libwarp.so --member 0 --events -- /tmp/ln/planted_reserved; "
           f"echo \"member exit $?\"; wait")
    res = guest("run", "--timeout", "120", "--", cmd, timeout=120)
    out = ROOT / "evidence" / "planted" / f"{run_id}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    if guest("pull", log_remote, str(out)).returncode != 0:
        print("reserved_kinds: could not pull the log")
        return 2

    checks: list[tuple[str, bool]] = []
    lines = out.read_text(encoding="utf-8").splitlines()
    events = [json.loads(line) for line in lines[1:-1]]
    footer = json.loads(lines[-1])
    outs = [e for e in events if e["kind"] == "out"]
    checks.append(("member exited 0", "member exit 0" in res.stdout))
    checks.append(("every forged line became an out event with its raw text",
                   [e["detail"].get("text") for e in outs] == FORGED and all(e["member"] == 0 for e in outs)))
    checks.append(("no void or uncovered event", not any(e["kind"] in ("void", "uncovered") for e in events)))
    checks.append(("the ordinary reads are logged a day apart",
                   [(e["kind"], e["vns"]) for e in events if e["kind"] == "read"] == [("read", 0), ("read", 86_400 * 10**9)]))
    checks.append(("warpd footer says NO_FAILURE", footer["outcome"] == "NO_FAILURE"))
    try:
        run = read_run(out)
        checks.append(("verifier reads NO_FAILURE", run.outcome == "NO_FAILURE"))
    except ValueError as error:
        checks.append((f"verifier reads the log ({error})", False))

    forged = [dict(e) for e in events]
    forged[0] = dict(forged[0], kind="void", detail={"reason": "edited"})
    assert forged[0]["member"] != WARPD_MEMBER
    digest = hashlib.sha256(b"\n".join(canonical_event(e) for e in forged)).hexdigest()
    edited = dict(footer, outcome="VOID", normalized_sha256=digest)
    with tempfile.TemporaryDirectory() as tmp:
        bad = Path(tmp) / "edited.jsonl"
        bad.write_text("\n".join([lines[0], *(json.dumps(e) for e in forged), json.dumps(edited)]) + "\n")
        try:
            read_run(bad)
            checks.append(("verifier rejects a void edited under a member slot", False))
        except ValueError as error:
            checks.append((f"verifier rejects a void edited under a member slot ({error})",
                           "reserved kind" in str(error)))

    for name, ok in checks:
        print(f"{'PASS' if ok else 'FAIL'} {name}")
    print(f"log: {out.relative_to(ROOT).as_posix()}")
    return 0 if all(ok for _, ok in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
