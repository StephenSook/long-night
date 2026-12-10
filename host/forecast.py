"""Forecast when an alarm table fills from its early occupancy samples."""

from __future__ import annotations

import argparse
import json
import math
import operator
import random
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

if __package__:
    from .refmodel import DAY_NS, HOUR_NS, events
else:
    from refmodel import DAY_NS, HOUR_NS, events

DEFAULT_CUTOFF = 20
DEFAULT_RESAMPLES = 10_000
DEFAULT_BLOCK_HOURS = 48
CALIBRATION_SEEDS = 200
PASS_BAND = (0.93, 0.97)


@dataclass(frozen=True)
class Forecast:
    day: float
    low: float
    high: float


def samples_before(records, cutoff_day: float) -> tuple[list[tuple[int, int]], int]:
    if not math.isfinite(cutoff_day) or cutoff_day <= 0:
        raise ValueError("cutoff day must be finite and positive")
    samples = []
    capacity = None
    for event in records:
        if event.get("type") != "event" or event.get("kind") != "table_used":
            continue
        vns = event.get("vns")
        if type(vns) is not int or vns < 0:
            raise ValueError("table_used requires a nonnegative integer vns")
        if vns > cutoff_day * DAY_NS:
            continue
        detail = event.get("detail")
        if not isinstance(detail, dict):
            raise ValueError("table_used requires a detail object")
        used, sample_capacity = detail.get("used"), detail.get("capacity")
        if (type(used) is not int or type(sample_capacity) is not int
                or sample_capacity < 1 or not 0 <= used <= sample_capacity):
            raise ValueError("expected integer occupancy between zero and capacity")
        if capacity is not None and sample_capacity != capacity:
            raise ValueError("table capacity changed inside the fitting window")
        if samples and vns <= samples[-1][0]:
            raise ValueError("table_used times must be strictly increasing")
        if used == sample_capacity:
            raise ValueError("table already reached capacity inside the fitting window")
        capacity = sample_capacity
        samples.append((vns, used))
    if capacity is None:
        raise ValueError("no table_used samples at or before the cutoff")
    return samples, capacity


def _sumprod(x, y) -> float:
    return sum(map(operator.mul, x, y))


sumprod = getattr(math, "sumprod", _sumprod)


def _block_effects(residuals: list[float], weights: list[float], length: int) -> list:
    """Cache each input block's effects on the fitted mean and slope."""
    n = len(residuals)
    starts = range(n - length + 1)
    effects = []
    for offset in range(0, n, length):
        target = weights[offset:offset + length]
        blocks = (residuals[start:start + len(target)] for start in starts)
        effects.append([(sum(block), sumprod(target, block)) for block in blocks])
    return effects


def _percentile(sorted_values: list[float], proportion: float) -> float:
    # Inverse empirical CDF. This also preserves infinite upper endpoints.
    return sorted_values[math.ceil(proportion * len(sorted_values)) - 1]


def forecast(samples: list[tuple[int, int]], capacity: int, *,
             resamples: int = DEFAULT_RESAMPLES, seed: int = 0, iid: bool = False,
             block_hours: float = DEFAULT_BLOCK_HOURS) -> Forecast:
    n = len(samples)
    if n < 3 or resamples < 1 or not math.isfinite(block_hours) or block_hours <= 0:
        raise ValueError("need three samples, positive resamples and a positive block duration")
    times = [vns / HOUR_NS for vns, _ in samples]
    if any(b <= a for a, b in zip(times, islice(times, 1, None))):
        raise ValueError("sample times must be strictly increasing")
    used = [value for _, value in samples]
    mean_x = sum(times) / n
    mean_y = sum(used) / n
    weights = [t - mean_x for t in times]
    sxx = sumprod(weights, weights)
    slope = sumprod(weights, used) / sxx
    if slope <= 0 or max(used) >= capacity:
        raise ValueError("forecast requires positive growth and an unfilled table")
    residuals = [y - mean_y - slope * x for x, y in zip(weights, used)]
    rng = random.Random(seed)

    def crossing(y: float, growth: float) -> float:
        return (mean_x + (capacity - y) / growth) / 24 if growth > 0 else math.inf

    predictions = []
    if iid:
        for _ in range(resamples):
            draw = rng.choices(residuals, k=n)
            predictions.append(crossing(mean_y + sum(draw) / n,
                                        slope + sumprod(weights, draw) / sxx))
    else:
        # Interpret the duration at the average sampling rate. Keep at least
        # two possible starts and truncate the last block at the sample count.
        length = min(n - 1, max(1, round(block_hours * (n - 1) / (times[-1] - times[0]))))
        effects = _block_effects(residuals, weights, length)
        starts = range(n - length + 1)
        for _ in range(resamples):
            offsets = rng.choices(starts, k=len(effects))
            sum_y = sum_xy = 0.0
            for block, offset in zip(effects, offsets):
                dy, dxy = block[offset]
                sum_y += dy
                sum_xy += dxy
            predictions.append(crossing(mean_y + sum_y / n, slope + sum_xy / sxx))
    predictions.sort()
    return Forecast(crossing(mean_y, slope), _percentile(predictions, 0.025),
                    _percentile(predictions, 0.975))


def calibrate(*, seeds: int = CALIBRATION_SEEDS, resamples: int = DEFAULT_RESAMPLES,
              seed: int = 0, cutoff_day: float = DEFAULT_CUTOFF) -> tuple[int, int]:
    if seeds < 1:
        raise ValueError("calibration needs at least one scenario seed")
    block_hits = iid_hits = 0
    for scenario_seed in range(seeds):
        records = list(events("ward-seeded", scenario_seed))
        samples, capacity = samples_before(records, cutoff_day)
        true_day = records[-1]["vns"] / DAY_NS
        block = forecast(samples, capacity, resamples=resamples, seed=seed + scenario_seed)
        iid = forecast(samples, capacity, resamples=resamples, seed=seed + scenario_seed, iid=True)
        block_hits += block.low <= true_day <= block.high
        iid_hits += iid.low <= true_day <= iid.high
    return block_hits, iid_hits


def _read_records(path: Path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            record = json.loads(line)
            if not isinstance(record, dict):
                raise ValueError("expected one JSON object per line")
            yield record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", nargs="?", type=Path, help="evidence or event-only JSON Lines")
    parser.add_argument("--cutoff-day", type=float, default=DEFAULT_CUTOFF)
    parser.add_argument("--seed", type=int, default=0, help="bootstrap RNG seed")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--iid", action="store_true")
    mode.add_argument("--calibrate", action="store_true")
    args = parser.parse_args()
    if args.calibrate == (args.log is not None):
        parser.error("provide either a log or --calibrate")
    try:
        if args.calibrate:
            block, iid = calibrate(seed=args.seed, cutoff_day=args.cutoff_day)
            n = CALIBRATION_SEEDS
            passed = PASS_BAND[0] <= block / n <= PASS_BAND[1]
            print(f"moving-block: {block}/{n} ({block / n:.1%}), "
                  f"{'PASS' if passed else 'UNCALIBRATED'}")
            print(f"iid: {iid}/{n} ({iid / n:.1%}), planted under-coverage "
                  f"{'reproduced' if iid / n < PASS_BAND[0] else 'not reproduced'}")
            return 0 if passed else 1
        samples, capacity = samples_before(_read_records(args.log), args.cutoff_day)
        result = forecast(samples, capacity, seed=args.seed, iid=args.iid)
        print(f"day {result.day:.6f}, nominal 95% interval "
              f"[{result.low:.6f}, {result.high:.6f}] (uncalibrated)")
    except (OSError, ValueError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
