#!/usr/bin/env python3
"""Pack the counted QNX guest logs for the site, losslessly.

The five logs of a case differ only in their first line, the header: every
event line and the result line are byte-identical. The pack keeps one copy
of those lines per case (`<case>.body.jsonl`) and each run's own header
line (`index.json`). A browser joins a header and its case body, which
gives back the exact bytes of that run's committed log. It then checks
the SHA-256 of those bytes against `log_sha256` from the runner's receipt
and recomputes the normalized event hash, the same hash the Python
verifier checks.

Before writing, this script runs the full counted check (the command in
JUDGES.md) and then checks every log: its SHA-256 equals the receipt, the
Python verifier reads it and its day rule passes, and its body equals the
case body byte for byte. With --check it writes nothing
and fails if the committed pack differs from what it would write.

Run from the repository root:

    python3 -m web.site.scripts.guest_evidence
    python3 -m web.site.scripts.guest_evidence --check
"""

import argparse
import contextlib
import hashlib
import io
import json
import sys
from pathlib import Path

from tools import verify_evidence
from tools.verify_evidence import RUNS_PER_CASE, load_receipts, passes_window, read_run, verify_logs

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "evidence/counted-3"
OUTPUT = ROOT / "web/site/public/evidence/counted-3"
FORMAT = "longnight-site-pack/1"
CASES = ("table", "wrap", "none")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build(source: Path = SOURCE, root: Path = ROOT) -> dict[str, bytes]:
    """Return the pack as {file name: bytes}. Raises ValueError if any log fails a check."""
    receipts_path = source / "runs.json"
    receipts_bytes = receipts_path.read_bytes()
    receipts = json.loads(receipts_bytes)["runs"]
    if root.resolve() == verify_evidence.ROOT.resolve():
        # The same check a judge runs: all logs, five per case, each against its receipt.
        # The logs are listed from the folder, not from the receipts, so a log with no receipt is seen.
        report = io.StringIO()
        with contextlib.redirect_stdout(report):
            counted = verify_logs(sorted(source.glob("*/*.jsonl")), counted=True,
                                  receipts=load_receipts(receipts_path))
        if not counted:
            raise ValueError("the counted check does not pass:\n" + report.getvalue().strip())
    on_disk = {path.relative_to(root).as_posix() for path in source.glob("*/*.jsonl")}
    if on_disk != {row["log"] for row in receipts}:
        raise ValueError("the logs in the folder and the logs on the receipts are not the same set")
    files: dict[str, bytes] = {}
    cases = []
    for case in CASES:
        rows = [row for row in receipts if row["case"] == case]
        if len(rows) != RUNS_PER_CASE:
            raise ValueError(f"{case}: expected {RUNS_PER_CASE} receipts, found {len(rows)}")
        body = None
        runs = []
        for row in rows:
            path = root / row["log"]
            data = path.read_bytes()
            if sha256(data) != row["log_sha256"]:
                raise ValueError(f"{row['log']}: SHA-256 differs from its receipt")
            run = read_run(path)
            if run.digest != row["normalized_sha256"] or not passes_window(run):
                raise ValueError(f"{row['log']}: the verifier does not pass this log")
            header, separator, rest = data.partition(b"\n")
            if not separator or not rest.endswith(b"\n") or b"\r" in data:
                raise ValueError(f"{row['log']}: unexpected line endings")
            if body is None:
                body = rest
            elif rest != body:
                raise ValueError(f"{row['log']}: events differ from the first {case} run")
            runs.append({
                "log": row["log"],
                "header": header.decode("utf-8"),
                "log_sha256": row["log_sha256"],
            })
        name = f"{case}.body.jsonl"
        files[name] = body
        cases.append({"case": case, "body": name, "body_sha256": sha256(body), "runs": runs})
    index = {
        "format": FORMAT,
        "about": "Lossless pack of the counted QNX guest logs. header + newline + body gives the bytes of each log. "
                 "Written by web/site/scripts/guest_evidence.py; do not edit by hand.",
        "receipts": source.relative_to(root).as_posix() + "/runs.json",
        "receipts_sha256": sha256(receipts_bytes),
        "cases": cases,
    }
    files["index.json"] = (json.dumps(index, indent=1) + "\n").encode("utf-8")
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="write nothing; fail if the committed pack is stale")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    try:
        files = build()
    except (OSError, ValueError, KeyError) as error:
        print(f"guest_evidence: FAIL {error}", file=sys.stderr)
        return 1
    if args.check:
        stale = [name for name, data in files.items()
                 if not (args.output / name).is_file() or (args.output / name).read_bytes() != data]
        extra = sorted(path.name for path in args.output.glob("*") if path.name not in files) if args.output.is_dir() else []
        for name in stale:
            print(f"guest_evidence: STALE {name}", file=sys.stderr)
        for name in extra:
            print(f"guest_evidence: UNEXPECTED {name}", file=sys.stderr)
        if stale or extra:
            print("Run python3 -m web.site.scripts.guest_evidence from the repository root.", file=sys.stderr)
            return 1
        print(f"guest_evidence: {len(files)} files match evidence/counted-3 ({RUNS_PER_CASE * len(CASES)} logs)")
        return 0
    args.output.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (args.output / name).write_bytes(data)
    print(f"guest_evidence: wrote {len(files)} files to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
