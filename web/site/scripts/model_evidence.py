#!/usr/bin/env python3
"""Write site fixtures from the Long Night reference model."""

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from host.refmodel import DAY_NS, events, scenario
from tools.verify_evidence import FORMAT, RUNS_PER_CASE, WINDOWS, _git, canonical_event

ROOT = Path(__file__).resolve().parents[3]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "web/site/public/evidence")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    code_sha = _git(ROOT, "log", "-1", "--format=%H", "--", "host/refmodel.py", "scenarios")
    prereg_sha = _git(ROOT, "log", "-1", "--format=%H", "--", "docs/PREREG.md")
    started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest = []
    for name in ("ward-quiet", "wrap"):
        config = scenario(name)
        seed = config["default_seed"]
        case = config["case"]
        run_id = f"model-{name}-{code_sha[:7]}"
        filename = f"model-{name}.jsonl"
        header = {
            "type": "header", "format": FORMAT, "run_id": run_id, "case": case,
            "scenario": name, "seed": seed, "code_sha": code_sha, "prereg_sha": prereg_sha,
            "guest_uname": "reference-model", "qemu_cmd": ["python3", "host/refmodel.py", name, "--events"],
            "started_utc": started,
        }
        records = list(events(name, seed))
        digest = hashlib.sha256(b"\n".join(map(canonical_event, records))).hexdigest()
        result = {
            "type": "result", "outcome": "FAIL_DETECTED",
            "failure_vns": next(record["vns"] for record in records if record["kind"] == "fail"),
            "events": len(records), "normalized_sha256": digest,
        }
        with (args.output / filename).open("w", encoding="utf-8", newline="\n") as stream:
            for record in (header, *records, result):
                stream.write(canonical_event(record).decode("ascii") + "\n")
        manifest.append({"file": filename, "source": "reference-model", "replay": True})
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    rules = ROOT / "web/site/src/prereg.json" if args.output == ROOT / "web/site/public/evidence" else args.output / "prereg.json"
    rules.write_text(json.dumps({
        "dayNs": str(DAY_NS), "windowsInThousandths": WINDOWS,
        "fixedDays": scenario("fixed")["duration_days"], "runsPerCase": RUNS_PER_CASE,
    }, indent=2) + "\n")


if __name__ == "__main__":
    main()
