#!/usr/bin/env python3
"""The failure-day forecast on one aged run's log, for lnbridge's failure card.

Runs on the QNX guest (python3 on the image), started by lnbridge
--forecast-helper once the run's log passes the cutoff day with no fault yet:

    python3 -I ln_forecast.py --log PATH --cutoff-day 20 --seed S

It reads only the complete lines of a log warpd may still be writing, keeps
the table_used samples up to the cutoff day, and runs host/forecast.py's own
forecast() on them: the same block bootstrap, 10,000 resamples, seeded with
the run's scenario seed (the header's seed, as in docs/FORECAST.md). It prints
one JSON line with the nominal 95% interval, labelled uncalibrated. A noise-free
fill (the ward-quiet bench) gives an interval of zero width. Exit 1 when the
log cannot be read or forecast.

The bench pushes host/forecast.py and host/refmodel.py beside this file; in the
repository they are found in host/.

Development and test tool, prototype, not for real-world use.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for place in (HERE, HERE.parents[1] / "host"):
    if (place / "forecast.py").is_file():
        sys.path.insert(0, str(place))
        break

from forecast import DEFAULT_RESAMPLES, forecast, samples_before  # noqa: E402


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", type=Path, required=True)
    ap.add_argument("--cutoff-day", type=float, required=True)
    ap.add_argument("--seed", type=int, required=True)
    args = ap.parse_args(argv)
    try:
        data = args.log.read_bytes()
        complete = data[: data.rfind(b"\n") + 1].decode("utf-8")
        records = [json.loads(line) for line in complete.splitlines() if line.strip()]
        samples, capacity = samples_before(records, args.cutoff_day)
        result = forecast(samples, capacity, resamples=DEFAULT_RESAMPLES, seed=args.seed)
    except (OSError, ValueError) as error:
        print(f"ln_forecast: {error}", file=sys.stderr)
        return 1
    print(json.dumps({"cutoff_day": args.cutoff_day, "samples": len(samples), "resamples": DEFAULT_RESAMPLES,
                      "bootstrap_seed": args.seed, "point_day": round(result.day, 6),
                      "low": round(result.low, 6), "high": round(result.high, 6), "label": "uncalibrated"},
                     sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
