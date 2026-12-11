"""Run and record the fresh host calibration defined in PREREG.md."""

import json
import math
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from host.forecast import forecast, samples_before, _wilson_95
from host.refmodel import DAY_NS, _ward_events, scenario

CUTOFF_DAY = 20
BLOCK_HOURS = 48
RESAMPLES = 10_000
SEEDS_PER_WORKLOAD = 200
BAND = (0.93, 0.97)
OUTPUT = ROOT / "evidence/forecast-fresh-2026-12-11/results.json"
WORKLOADS = (("ward-seeded", 4_186_273_000, 12),
             ("ward-seeded-lifetime-24h", 4_186_274_000, 24))
INPUTS = ("docs/PREREG.md", "docs/forecast-calibration-2026-12-11.py",
          "host/forecast.py", "host/refmodel.py", "scenarios/ward-seeded.json",
          "scenarios/ward-quiet.json")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def evaluate(config, seed):
    records = [{"type": "event", "vns": vns, "kind": kind, "detail": detail}
               for vns, kind, detail in _ward_events(config, seed)]
    try:
        if records[-1]["kind"] != "fail" or records[-1]["detail"]["reason"] != "table":
            raise ValueError("no table failure in the model record")
        failure_vns = records[-1]["vns"]
        failure_day = failure_vns / DAY_NS
        samples, capacity = samples_before(records, CUTOFF_DAY)
        estimate = forecast(samples, capacity, resamples=RESAMPLES, seed=seed,
                            block_hours=BLOCK_HOURS)
        if not (all(map(math.isfinite, (estimate.low, estimate.high, estimate.day)))
                and estimate.low <= estimate.high):
            raise ValueError("invalid forecast bounds or point estimate")
    except ValueError as error:
        return {"seed": seed, "hit": False, "error": str(error)}
    return {"seed": seed, "failure_vns": failure_vns, "failure_day": failure_day,
            "point_day": estimate.day, "low": estimate.low, "high": estimate.high,
            "hit": estimate.low <= failure_day <= estimate.high}


def main():
    if git("status", "--porcelain", "--untracked-files=all", "--", *INPUTS):
        raise SystemExit("Commit the protocol, runner and model inputs before the run.")
    protocol_sha = git("log", "-1", "--format=%H", "--", INPUTS[1])
    revision = git("rev-parse", "HEAD")
    if not protocol_sha:
        raise SystemExit("No committed protocol runner found.")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("x", encoding="utf-8") as output:
        started_utc = datetime.now(timezone.utc).isoformat()
        workloads = []
        for name, start, lifetime in WORKLOADS:
            config = scenario("ward-seeded") | {"transient_lifetime_hours": lifetime}
            rows = [evaluate(config, seed) for seed in range(start, start + SEEDS_PER_WORKLOAD)]
            hits = sum(row["hit"] for row in rows)
            errors = sum("error" in row for row in rows)
            coverage = hits / len(rows)
            passed = errors == 0 and BAND[0] <= coverage <= BAND[1]
            workloads.append({"name": name, "config": config, "seed_start": start,
                              "seed_end": start + len(rows) - 1, "runs": len(rows),
                              "hits": hits, "errors": errors, "coverage": coverage,
                              "wilson_95": _wilson_95(hits, len(rows)), "passed": passed,
                              "results": rows})
        passed = all(workload["passed"] for workload in workloads)
        json.dump({"protocol_sha": protocol_sha, "run_sha": revision,
                   "started_utc": started_utc, "python": sys.version.split()[0],
                   "cutoff_day": CUTOFF_DAY, "block_hours": BLOCK_HOURS,
                   "resamples": RESAMPLES, "bootstrap_seed": "scenario seed",
                   "pass_band": BAND, "passed": passed, "workloads": workloads},
                  output, indent=2, allow_nan=False)
        output.write("\n")
    for workload in workloads:
        print(f"{workload['name']}: {workload['hits']}/{workload['runs']} "
              f"({workload['coverage']:.1%}), {workload['errors']} errors, "
              f"{'PASS' if workload['passed'] else 'OUTSIDE GATE'}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
