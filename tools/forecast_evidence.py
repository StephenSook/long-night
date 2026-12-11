#!/usr/bin/env python3
"""Record host forecast calibration for both seed ranges."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from host.forecast import (
    CALIBRATION_SEEDS, DEFAULT_BLOCK_HOURS, DEFAULT_CUTOFF, DEFAULT_RESAMPLES,
    _calibration, _wilson_95,
)

INPUTS = ("host/forecast.py", "host/refmodel.py", "scenarios/ward-seeded.json")
OUTPUT = ROOT / "evidence/forecast/calibration.json"


def main() -> None:
    changes = subprocess.check_output(["git", "status", "--porcelain", "--", *INPUTS],
                                      cwd=ROOT, text=True)
    if changes:
        raise SystemExit("Commit the forecast inputs before generating calibration evidence.")
    code_sha = subprocess.check_output(["git", "log", "-1", "--format=%H", "--", *INPUTS],
                                       cwd=ROOT, text=True).strip()
    if not code_sha:
        raise SystemExit("No committed forecast inputs found.")

    runs = {}
    n = CALIBRATION_SEEDS
    for label, start in (("development", 10_000), ("final", 0)):
        result = _calibration(seeds=n, start_seed=start, resamples=DEFAULT_RESAMPLES,
                              cutoff_day=DEFAULT_CUTOFF, seed=0)
        runs[label] = {
            "seed_start": start,
            "seed_end": start + n - 1,
            "runs": n,
            "moving_block": {
                "hits": result.block_hits,
                "coverage": result.block_hits / n,
                "wilson_95": _wilson_95(result.block_hits, n),
                "mean_width_days": result.mean_width,
            },
            "iid": {
                "hits": result.iid_hits,
                "coverage": result.iid_hits / n,
            },
        }

    evidence = {
        "code_sha": code_sha,
        "scenario": "ward-seeded",
        "cutoff_day": DEFAULT_CUTOFF,
        "block_hours": DEFAULT_BLOCK_HOURS,
        "resamples": DEFAULT_RESAMPLES,
        "bootstrap_base_seed": 0,
        **runs,
    }
    text = json.dumps(evidence, indent=2, allow_nan=False) + "\n"
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(text, encoding="utf-8")
    print(OUTPUT.relative_to(ROOT))


if __name__ == "__main__":
    main()
