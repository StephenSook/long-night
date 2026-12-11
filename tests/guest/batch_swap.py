#!/usr/bin/env python3
"""Planted test: a binary swapped after the runner's check must not run.

Review finding (round 3): the runner pulled the guest copies back and
hashed them, then launched from /tmp/ln, which any other tool (coverage, a
planted test) also writes. A library swapped between the check and the
launch ran under a receipt naming the old hash.

Two arms, each swapping libwarp.so for a working mutant library
(libwarp-no-usleep.so) after the copies were checked:
  old  run1.sh from --old-ref, launched from /tmp/ln the old way. Expected
       to run the swapped library and print a status line: the defect.
  new  run1.sh from the working tree, launched from a private batch folder
       with SUMS. Expected to refuse the swapped library (exit 3, no
       status line), and to run once libwarp.so is restored (the control).

Writes evidence/planted/batch-swap-<UTC>.txt and a manifest entry.
Usage: python3 -I tests/guest/batch_swap.py [--old-ref REF] [--label TEXT]
"""
from __future__ import annotations

import argparse
import json
import re
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from engine.run_counted import BINARIES, git, guest  # noqa: E402
from tests.guest.planted_run import MANIFEST, sha256  # noqa: E402

MUTANT = ROOT / "build-qnx" / "libwarp" / "mutants" / "libwarp-no-usleep.so"
VENTD = ["--defect", "none", "--period-ms", "60000", "--days", "1"]


def push(local: Path, remote: str) -> None:
    if guest("push", str(local), remote, "--exec").returncode != 0:
        raise SystemExit(f"batch_swap: push of {local.name} to {remote} failed")


def header(path: Path, run_id: str) -> None:
    path.write_text(json.dumps({"type": "header", "format": "longnight-evidence/1", "run_id": run_id,
                                "case": "none", "scenario": "batch-swap", "seed": 0}) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--old-ref", default="7d46734")
    ap.add_argument("--label", default="")
    args = ap.parse_args()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    work = ROOT / ".private" / "batch-swap"
    work.mkdir(parents=True, exist_ok=True)
    binaries = {name: sha256(ROOT / rel) for name, rel in BINARIES.items()}
    old_run1 = work / "run1-old.sh"
    old_run1.write_text(git("show", f"{args.old_ref}:engine/guest/run1.sh") + "\n")
    hdr = work / "hdr"
    header(hdr, f"batch-swap-{stamp}")
    transcript = []

    # Old arm: /tmp/ln, the copies checked, then libwarp.so swapped.
    for name, rel in BINARIES.items():
        push(ROOT / rel, f"/tmp/ln/{name}")
    push(old_run1, "/tmp/ln/run1-old.sh")
    push(hdr, "/tmp/ln/batch-swap.hdr")
    pulled = work / "pulled"
    guest("pull", "/tmp/ln/libwarp.so", str(pulled))
    checked = sha256(pulled) == binaries["libwarp.so"]
    push(MUTANT, "/tmp/ln/libwarp.so")
    log = f"/tmp/ln/batch-swap-old-{stamp}.jsonl"
    old = guest("run", "--timeout", "300", "--",
                " ".join(["/tmp/ln/run1-old.sh", log, "/tmp/ln/batch-swap.hdr", "--", *VENTD]), timeout=300)
    old_status = re.findall(rf"^run1-status {re.escape(log)} ventd=(\d+) warpd=(\d+)$", old.stdout, re.M)
    transcript += [f"== old arm: run1.sh at {args.old_ref}, launched from /tmp/ln", f"guest exit: {old.returncode}",
                   old.stdout.strip()]

    # New arm: a private batch folder with SUMS.
    batch = f"/tmp/ln/batch-swap-{secrets.token_hex(6)}"
    if guest("run", "--timeout", "30", "--", f"mkdir -m 700 {batch}").returncode != 0:
        raise SystemExit("batch_swap: could not make the batch folder")
    for name, rel in BINARIES.items():
        push(ROOT / rel, f"{batch}/{name}")
    push(ROOT / "engine" / "guest" / "run1.sh", f"{batch}/run1.sh")
    push(hdr, f"{batch}/hdr")
    sums = work / "SUMS"
    sums.write_text("".join(f"{binaries[name]} {name}\n" for name in BINARIES))
    push(sums, f"{batch}/SUMS")
    results = {}
    for arm, library in (("swapped", MUTANT), ("restored", ROOT / "build-qnx" / "libwarp" / "libwarp.so")):
        push(library, f"{batch}/libwarp.so")
        log = f"{batch}/{arm}.jsonl"
        res = guest("run", "--timeout", "300", "--",
                    " ".join([f"{batch}/run1.sh", batch, log, f"{batch}/hdr", "--", *VENTD]), timeout=300)
        results[arm] = (res, log)
        transcript += [f"== new arm, libwarp.so {arm}: run1.sh from the working tree, launched from {batch}",
                       f"guest exit: {res.returncode}", res.stdout.strip()]

    def status(arm: str) -> list:
        res, log = results[arm]
        return re.findall(rf"^run1-status {re.escape(log)} ventd=(\d+) warpd=(\d+)$", res.stdout, re.M)

    def hashed(arm: str) -> int:
        return len(re.findall(rf"^run1-hashes {re.escape(batch)} ok$", results[arm][0].stdout, re.M))

    swapped = results["swapped"][0]
    checks = [
        ("old arm: the runner's pull-back check passed before the swap", checked),
        ("old arm (the defect): run1.sh ran the swapped library and printed a clean status line",
         old_status == [("0", "0")]),
        ("new arm: with libwarp.so swapped, run1.sh stops with exit 3 and names the file",
         swapped.returncode == 3 and "run1: libwarp.so hash" in swapped.stdout),
        ("new arm: with libwarp.so swapped, no re-hash line and no status line", hashed("swapped") == 0
         and status("swapped") == []),
        ("new arm control: with libwarp.so restored, one re-hash line and a clean status line",
         hashed("restored") == 1 and status("restored") == [("0", "0")] and results["restored"][0].returncode == 0),
    ]
    for name, ok in checks:
        print(f"{'PASS' if ok else 'FAIL'} {name}")
    rc = 0 if all(ok for _, ok in checks) else 1
    out = ROOT / "evidence" / "planted" / f"batch-swap-{stamp}.txt"
    out.write_text("\n".join(transcript) + "\n")
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {"runs": []}
    manifest["runs"].append({
        "run_id": f"batch-swap-{stamp}", "test": "batchswap", "label": args.label,
        "code_sha": git("rev-parse", "HEAD"),
        "binary_sha256": dict(binaries, **{"libwarp-no-usleep.so": sha256(MUTANT)}),
        "log": out.relative_to(ROOT).as_posix(),
        "checks": [{"name": name, "pass": ok} for name, ok in checks], "rc": rc,
    })
    MANIFEST.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"log: {out.relative_to(ROOT).as_posix()} rc={rc}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
