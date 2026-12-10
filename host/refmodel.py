"""Scenario-level event model for the planted ventd defects."""

from __future__ import annotations

import argparse
import json
from collections import deque
from collections.abc import Iterator
from pathlib import Path

HOUR_NS = 3_600_000_000_000
DAY_NS = 24 * HOUR_NS
MASK64 = (1 << 64) - 1
SCENARIO_DIR = Path(__file__).resolve().parents[1] / "scenarios"
SCENARIOS = ("ward-quiet", "ward-seeded", "wrap", "fixed")


def scenario(name: str) -> dict:
    if name not in SCENARIOS:
        raise ValueError(f"unknown scenario: {name}")
    values = json.loads((SCENARIO_DIR / f"{name}.json").read_text(encoding="utf-8"))
    if "base" in values:
        return scenario(values["base"]) | values
    return values


class SplitMix64:
    def __init__(self, seed: int):
        if type(seed) is not int or not 0 <= seed <= MASK64:
            raise ValueError("seed must be an unsigned 64-bit integer")
        self.state = seed

    def draw(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & MASK64
        value = self.state
        value = ((value ^ (value >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        value = ((value ^ (value >> 27)) * 0x94D049BB133111EB) & MASK64
        return value ^ (value >> 31)


def _ward_events(config: dict, seed: int) -> Iterator[tuple[int, str, dict]]:
    rng = SplitMix64(seed)
    capacity = config["capacity"]
    lifetime = config.get("transient_lifetime_hours", 0)
    fixed = config["case"] == "none"
    hourly = config["permanent_alarms_per_hour"]
    final_hour = config["duration_days"] * 24 if fixed else (capacity + hourly - 1) // hourly
    transient: deque[tuple[int, int]] = deque()
    used = 0
    alarm_id = 0
    yield 0, "table_used", {"used": used, "capacity": capacity}
    for hour in range(1, final_hour + 1):
        vns = hour * HOUR_NS
        extra = lifetime > 0 and rng.draw() % config["transient_draw_modulus"] == 0
        while transient and transient[0][0] == hour:
            _, expired_id = transient.popleft()
            used -= 1
            yield vns, "alarm_free", {"id": expired_id, "transient": True}
        for is_transient in [False] * hourly + [True] * extra:
            alarm_id += 1
            used += 1
            detail = {"id": alarm_id, "transient": is_transient}
            yield vns, "alarm_add", detail
            if is_transient:
                transient.append((hour + lifetime, alarm_id))
            if fixed:
                used -= 1
                yield vns, "alarm_free", detail
            elif used == capacity:
                break
        yield vns, "table_used", {"used": used, "capacity": capacity}
        if used == capacity:
            yield vns, "fail", {"reason": "table"}
            return


def _wrap_events(config: dict) -> Iterator[tuple[int, str, dict]]:
    limit = 1 << (config["counter_bits"] - 1)
    for tick, signed in ((0, 0), (limit - 1, limit - 1), (limit, -limit)):
        yield tick * config["tick_ns"], "read", {"tick": signed}
    yield limit * config["tick_ns"], "fail", {"reason": "wrap"}


def events(name: str, seed: int | None = None) -> Iterator[dict]:
    """Yield ordered model events, with slots zero and sequence starting at zero."""
    config = scenario(name)
    seed = config["default_seed"] if seed is None else seed
    if type(seed) is not int or not 0 <= seed <= MASK64:
        raise ValueError("seed must be an unsigned 64-bit integer")
    records = _wrap_events(config) if name == "wrap" else _ward_events(config, seed)
    for seq, (vns, kind, detail) in enumerate(records):
        yield {"type": "event", "seq": seq, "vns": vns, "member": 0, "tid": 0,
               "kind": kind, "detail": detail}


def failure_vns(name: str, seed: int | None = None) -> int | None:
    return next((event["vns"] for event in events(name, seed) if event["kind"] == "fail"), None)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=SCENARIOS)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--events", action="store_true", help="print model event lines")
    args = parser.parse_args()
    try:
        if args.events:
            for event in events(args.scenario, args.seed):
                print(json.dumps(event, sort_keys=True, separators=(",", ":")))
        else:
            failure = failure_vns(args.scenario, args.seed)
            print(f"{failure / DAY_NS:.6f}" if failure is not None else "NO_FAILURE")
    except ValueError as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
