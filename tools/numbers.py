#!/usr/bin/env python3
"""Check published number markers against scenario constants and calibration evidence."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    # The script name also belongs to a standard-library module.
    if sys.path and Path(sys.path[0]).resolve() == ROOT / "tools":
        sys.path.pop(0)
    sys.path.insert(0, str(ROOT))

from decimal import Decimal

from host.refmodel import DAY_NS, HOUR_NS, scenario

TOKEN = re.compile(r"<!--\s*(n:.*?|/n\s*)-->", re.DOTALL)
KEY = re.compile(r"n:([a-z][a-z0-9_]*)\s*")
FORMATS = {".md", ".markdown", ".html", ".htm"}


def published_values(root: Path = ROOT) -> dict[str, str]:
    quiet = scenario("ward-quiet")
    wrap = scenario("wrap")
    fixed = scenario("fixed")
    seeded = scenario("ward-seeded")
    capacity = quiet["capacity"]
    hourly = quiet["permanent_alarms_per_hour"]
    table_hour = (capacity + hourly - 1) // hourly
    wrap_ticks = 1 << (wrap["counter_bits"] - 1)
    table_day = Decimal(table_hour * HOUR_NS) / DAY_NS
    wrap_day = Decimal(wrap_ticks * wrap["tick_ns"]) / DAY_NS
    values = {
        "table_capacity": f"{capacity:,}",
        "table_hour": f"{table_hour:,}",
        "table_day": f"{table_day:.2f}",
        "table_day_4": f"{table_day:.4f}",
        "table_day_6": f"{table_day:.6f}",
        "wrap_day": f"{wrap_day:.2f}",
        "wrap_day_4": f"{wrap_day:.4f}",
        "wrap_day_6": f"{wrap_day:.6f}",
        "wrap_ticks": f"{wrap_ticks:,}",
        "wrap_counter_bits": str(wrap["counter_bits"]),
        "tick_ms": f"{Decimal(wrap['tick_ns']) / 1_000_000:g}",
        "fixed_days": f"{fixed['duration_days']:,}",
        "permanent_alarms_per_hour": str(hourly),
        "transient_lifetime_hours": str(seeded["transient_lifetime_hours"]),
        "transient_draw_modulus": str(seeded["transient_draw_modulus"]),
    }
    evidence = json.loads((root / "evidence/forecast/calibration.json").read_text(encoding="utf-8"))
    for name in ("development", "final"):
        run = evidence[name]
        block, iid = run["moving_block"], run["iid"]
        low, high = block["wilson_95"]
        prefix = f"forecast_{name}"
        values.update({
            f"{prefix}_runs": str(run["runs"]),
            f"{prefix}_block_hits": str(block["hits"]),
            f"{prefix}_block_coverage": f"{block['coverage']:.1%}",
            f"{prefix}_wilson_low": f"{low:.2%}",
            f"{prefix}_wilson_high": f"{high:.2%}",
            f"{prefix}_mean_width": f"{block['mean_width_days']:.6f}",
            f"{prefix}_iid_hits": str(iid["hits"]),
            f"{prefix}_iid_coverage": f"{iid['coverage']:.1%}",
        })
    return values


def check(root: Path) -> bool:
    paths = [root / "README.md"]
    for directory in ("docs", "web"):
        paths.extend(path for path in (root / directory).rglob("*")
                     if path.suffix.lower() in FORMATS and path.is_file())
    values = published_values(root)
    errors = count = 0
    for path in sorted(paths):
        text = path.read_text(encoding="utf-8")
        opening = None
        for token in TOKEN.finditer(text):
            where = f"{path.relative_to(root)}:{text.count(chr(10), 0, token.start()) + 1}"
            marker = token[1]
            if marker.startswith("n:"):
                if opening is not None:
                    print(f"{where}: nested number marker")
                    errors += 1
                opening = token
                continue
            if opening is None:
                print(f"{where}: number marker has no opening")
                errors += 1
                continue
            name = KEY.fullmatch(opening[1])
            key = name[1] if name else opening[1]
            actual = text[opening.end():token.start()]
            expected = values.get(key)
            count += 1
            if expected is None:
                print(f"{where}: unknown number key {key!r}")
                errors += 1
            elif actual != expected:
                print(f"{where}: {key} expected {expected!r}, got {actual!r}")
                errors += 1
            opening = None
        if opening is not None:
            print(f"{path.relative_to(root)}: unclosed number marker")
            errors += 1
    print(f"numbers: checked {count} marker(s), {errors} error(s)")
    return errors == 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--list", action="store_true")
    action.add_argument("--check", action="store_true")
    args = parser.parse_args()
    try:
        if args.list:
            for key, value in sorted(published_values().items()):
                print(f"{key}={value}")
            return 0
        return 0 if check(ROOT) else 1
    except (OSError, ValueError) as error:
        print(f"numbers: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
