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


@dataclass(frozen=True)
class _Calibration:
    block_hits: int
    iid_hits: int
    mean_width: float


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


def _prediction_errors(residuals, weights, length, effects, rng, resamples,
                       crossing_offset, sxx) -> list[float] | None:
    """Bootstrap occupancy prediction errors at the fitted crossing hour."""
    n = len(residuals)
    if n // length < 3:
        return None

    # A block's contribution to the error of the extrapolated occupancy.
    # Cache the design terms used to remove the fitted mean and slope.
    slope_weight = crossing_offset / sxx
    design = []
    observed = []
    for start in range(0, n, length):
        block_x = weights[start:start + length]
        block_y = residuals[start:start + length]
        x_sum = sum(block_x)
        design.append((len(block_x) / n + slope_weight * x_sum,
                       x_sum / n + slope_weight * sumprod(block_x, block_x)))
        observed.append(sum(block_y) / n + slope_weight * sumprod(block_x, block_y))
    observed_se = math.hypot(*observed)
    if observed_se == 0:
        return None

    errors = []
    starts = range(n - length + 1)
    for _ in range(resamples):
        offsets = rng.choices(starts, k=len(effects))
        blocks = [block[offset] for block, offset in zip(effects, offsets)]
        mean_shift = sum(dy for dy, _ in blocks) / n
        slope_shift = sum(dxy for _, dxy in blocks) / sxx
        fit_error = mean_shift + crossing_offset * slope_shift
        sample_se = math.hypot(*(
            dy / n + slope_weight * dxy - mean_shift * mean_term - slope_shift * slope_term
            for (dy, dxy), (mean_term, slope_term) in zip(blocks, design)
        ))
        if sample_se > 0:
            fit_error *= observed_se / sample_se
        elif fit_error != 0:
            fit_error = math.copysign(math.inf, fit_error)
        errors.append(fit_error - rng.choice(residuals))
    return errors


def forecast(samples: list[tuple[int, int]], capacity: int, *,
             resamples: int = DEFAULT_RESAMPLES, seed: int = 0, iid: bool = False,
             block_hours: float = DEFAULT_BLOCK_HOURS) -> Forecast:
    n = len(samples)
    if (n < 3 or type(resamples) is not int or resamples < 1
            or not math.isfinite(block_hours) or block_hours <= 0):
        raise ValueError("need three samples, positive resamples and a positive block duration")
    if type(capacity) is not int or capacity < 1:
        raise ValueError("capacity must be a positive integer")
    if any(type(vns) is not int or vns < 0 for vns, _ in samples):
        raise ValueError("sample times must be nonnegative integer nanoseconds")
    if any(type(value) is not int or not 0 <= value < capacity for _, value in samples):
        raise ValueError("forecast requires an unfilled table and nonnegative integer occupancy")
    times = [vns / HOUR_NS for vns, _ in samples]
    if any(b <= a for a, b in zip(times, islice(times, 1, None))):
        raise ValueError("sample times must be strictly increasing")
    used = [value for _, value in samples]
    mean_x = sum(times) / n
    mean_y = sum(used) / n
    weights = [t - mean_x for t in times]
    sxx = sumprod(weights, weights)
    slope = sumprod(weights, used) / sxx
    if slope <= 0:
        raise ValueError("forecast requires positive growth and an unfilled table")
    residuals = [y - mean_y - slope * x for x, y in zip(weights, used)]
    rng = random.Random(seed)

    def crossing(y: float, growth: float) -> float:
        return (mean_x + (capacity - y) / growth) / 24 if growth > 0 else math.inf

    day = crossing(mean_y, slope)
    if not any(residuals):
        return Forecast(day, day, day)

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
        crossing_offset = (capacity - mean_y) / slope
        errors = _prediction_errors(residuals, weights, length, effects, rng, resamples,
                                    crossing_offset, sxx)
        if errors is not None:
            errors.sort()
            # Convert occupancy error to crossing time using the fitted rate.
            return Forecast(day, day + _percentile(errors, 0.025) / slope / 24,
                            day + _percentile(errors, 0.975) / slope / 24)
        # Use the original percentile interval when too few blocks can
        # estimate error, or all observed block contributions are zero.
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
    return Forecast(day, _percentile(predictions, 0.025),
                    _percentile(predictions, 0.975))


def forecast_of_log(log: Path, seed: int, cutoff_day: float, resamples: int) -> dict:
    """The forecast on a run's own log: the table samples up to cutoff_day only.

    Says whether the run's own failure day lies inside the 95% interval. The
    bootstrap is seeded with the scenario seed, as in the host calibration.
    """
    records = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    samples, capacity = samples_before(records, cutoff_day)
    result = forecast(samples, capacity, resamples=resamples, seed=seed)
    failure = records[-1].get("failure_vns") if records and records[-1].get("type") == "result" else None
    day = None if failure is None else round(failure / DAY_NS, 6)
    low, high = round(result.low, 6), round(result.high, 6)
    return {"cutoff_day": cutoff_day, "resamples": resamples, "bootstrap_seed": seed,
            "point_day": round(result.day, 6), "low": low, "high": high, "failure_day": day,
            "hit": day is not None and low <= day <= high, "label": "uncalibrated"}


def calibrate(*, seeds: int = CALIBRATION_SEEDS, resamples: int = DEFAULT_RESAMPLES,
              seed: int = 0, cutoff_day: float = DEFAULT_CUTOFF,
              start_seed: int = 0) -> tuple[int, int]:
    """Return block and iid hit counts over consecutive scenario seeds."""
    result = _calibration(seeds=seeds, resamples=resamples, seed=seed,
                          cutoff_day=cutoff_day, start_seed=start_seed)
    return result.block_hits, result.iid_hits


def _calibration(*, seeds: int = CALIBRATION_SEEDS, resamples: int = DEFAULT_RESAMPLES,
                 seed: int = 0, cutoff_day: float = DEFAULT_CUTOFF,
                 start_seed: int = 0) -> _Calibration:
    if type(seeds) is not int or seeds < 1:
        raise ValueError("calibration needs at least one scenario seed")
    block_hits = iid_hits = 0
    total_width = 0.0
    for scenario_seed in range(start_seed, start_seed + seeds):
        records = list(events("ward-seeded", scenario_seed))
        samples, capacity = samples_before(records, cutoff_day)
        if records[-1]["kind"] != "fail":
            raise ValueError(f"no failure day for scenario seed {scenario_seed}")
        true_day = records[-1]["vns"] / DAY_NS
        block = forecast(samples, capacity, resamples=resamples, seed=seed + scenario_seed)
        iid = forecast(samples, capacity, resamples=resamples, seed=seed + scenario_seed, iid=True)
        block_hits += block.low <= true_day <= block.high
        iid_hits += iid.low <= true_day <= iid.high
        total_width += block.high - block.low
    return _Calibration(block_hits, iid_hits, total_width / seeds)


def _wilson_95(hits: int, n: int) -> tuple[float, float]:
    z = 1.959963984540054
    rate = hits / n
    denominator = 1 + z * z / n
    center = (rate + z * z / (2 * n)) / denominator
    half_width = z * math.sqrt((rate * (1 - rate) + z * z / (4 * n)) / n) / denominator
    return max(0.0, center - half_width), min(1.0, center + half_width)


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
            result = _calibration(seed=args.seed, cutoff_day=args.cutoff_day)
            n = CALIBRATION_SEEDS
            block, iid = result.block_hits, result.iid_hits
            passed = PASS_BAND[0] <= block / n <= PASS_BAND[1]
            low, high = _wilson_95(block, n)
            print(f"moving-block: {block}/{n} ({block / n:.1%}), "
                  f"{'PASS' if passed else 'UNCALIBRATED'}")
            print(f"Wilson 95% interval: [{low:.2%}, {high:.2%}]")
            print(f"mean interval width: {result.mean_width:.6f} days")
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
