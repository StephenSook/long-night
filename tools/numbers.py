#!/usr/bin/env python3
"""Check published numbers against the code and the committed evidence.

--check: the marked values (<!-- n:key -->value<!-- /n -->) in README.md,
docs/ and web/ against scenario constants and the forecast calibration.

--headlines: the headline numbers in README.md, JUDGES.md and the site pages
(web/site/*.html, or the built pages with --pages web/site/dist). Each value
is computed from the committed evidence it comes from (receipts and logs
under evidence/, and docs/coverage.json). Each claim is a short phrase that
must appear word for word with that value, so a changed number or a reworded
claim fails until this file is updated with it. A stray 2-decimal failure day
or a 3,6xx horizon that is not the evidence's own value also fails.
"""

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
REQUIRED_MARKERS = {
    "permanent_alarms_per_hour", "table_capacity", "table_hour", "table_day_4", "wrap_counter_bits",
    "tick_ms", "wrap_ticks", "wrap_day_4", "fixed_days", "transient_draw_modulus", "transient_lifetime_hours",
    "forecast_development_runs", "forecast_development_block_hits", "forecast_development_block_coverage",
    "forecast_development_mean_width", "forecast_development_iid_hits", "forecast_final_runs",
    "forecast_final_block_hits", "forecast_final_block_coverage", "forecast_final_wilson_low",
    "forecast_final_wilson_high", "forecast_final_mean_width", "forecast_final_iid_hits", "forecast_final_iid_coverage",
}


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
    seen = set()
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
            seen.add(key)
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
    for key in sorted(REQUIRED_MARKERS - seen):
        print(f"numbers: missing number marker {key}")
        errors += 1
    print(f"numbers: checked {count} marker(s), {errors} error(s)")
    return errors == 0


def _runs(root: Path, relative: str) -> list[dict]:
    return json.loads((root / relative).read_text(encoding="utf-8"))["runs"]


def _only(values: set, what: str):
    if len(values) != 1:
        raise ValueError(f"{what}: expected one value in the evidence, found {sorted(values, key=str)}")
    return next(iter(values))


def _log_end(path: Path) -> tuple[dict, dict]:
    """The last event and the result footer of a longnight-evidence/1 log."""
    last = result = None
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            record = json.loads(line)
            if record.get("type") == "event":
                last = record
            elif record.get("type") == "result":
                result = record
    if last is None or result is None:
        raise ValueError(f"{path}: no event or no result footer")
    return last, result


def _horizon_day(root: Path, logs: list[str], what: str) -> str:
    """The day every log reached, read from its own horizon event, as a whole number of days."""
    days = set()
    for log in logs:
        last, result = _log_end(root / log)
        if last["kind"] != "horizon" or result["outcome"] != "NO_FAILURE":
            raise ValueError(f"{log}: {what} did not end at its horizon with NO_FAILURE")
        days.add(Decimal(last["vns"]) / DAY_NS)
    day = _only(days, what)
    if day != day.to_integral_value():
        raise ValueError(f"{what}: horizon day {day} is not a whole day")
    return f"{int(day):,}"


def _failure_day(root: Path, runs: list[dict], case: str) -> Decimal:
    from tools.verify_evidence import read_run
    from tools.verify_realprog import read_log

    times = set()
    for record in runs:
        path = root / record["log"]
        if case.startswith("mqtt-"):
            result = read_log(path, {case})["result"]
            failure = result["failure_vns"] if result["outcome"] == "FAIL_DETECTED" else None
        else:
            run = read_run(path)
            failure = run.failure_vns if run.case == case else None
        if failure is None:
            raise ValueError(f"{path}: no failure for {case}")
        times.add(failure)
    return Decimal(_only(times, f"{case} failure")) / DAY_NS


def headline_values(root: Path = ROOT) -> dict[str, str]:
    """Every headline number, computed from the committed evidence it comes from."""
    counted = _runs(root, "evidence/counted-3/runs.json")
    cases: dict[str, list[dict]] = {}
    for run in counted:
        cases.setdefault(run["case"], []).append(run)
    per_case = _only({len(runs) for runs in cases.values()}, "counted-3 runs per case")
    table = _failure_day(root, cases["table"], "table")
    wrap = _failure_day(root, cases["wrap"], "wrap")
    multi = _runs(root, "evidence/counted-mp/runs.json")
    multi_cases: dict[str, int] = {}
    for run in multi:
        multi_cases[run["case"]] = multi_cases.get(run["case"], 0) + 1
    mqtt = _runs(root, "evidence/real-program/coremqtt/runs.json")
    bug = [run for run in mqtt if run["case"] == "mqtt-v2.2.0"]
    fixed_release = [run for run in mqtt if run["case"] == "mqtt-v2.3.0"]
    mqtt_day = _failure_day(root, bug, "mqtt-v2.2.0")
    last, _ = _log_end(root / fixed_release[0]["log"])
    wrappers = json.loads((root / "docs/coverage.json").read_text(encoding="utf-8"))["wrappers"]
    statuses = [row["status"] for row in wrappers]
    forecast = _runs(root, "evidence/forecast-on-target/runs.json")
    fkey_dir = "evidence/fkey-panel/twin-fkey-panel-20261212T030730Z"
    fkey = json.loads((root / fkey_dir / "fkey.json").read_text(encoding="utf-8"))
    pressed = re.search(r"virtual day ([0-9]+\.[0-9]{6})", fkey["body"]["message"])
    if fkey.get("status") != 200 or not pressed:
        raise ValueError(f"{fkey_dir}/fkey.json: no accepted F press with its virtual day")
    fkey_runs = json.loads(_only({json.dumps(run["aged_runs"]) for run in _runs(root, "evidence/fkey-panel/runs.json")
                                  if run["run_id"] == "twin-fkey-panel-20261212T030730Z"}, "F-key bench receipt"))
    # aged.builds says which aged run ran the fixed build: "aged run N build fixed".
    builds = (root / fkey_dir / "aged.builds").read_text(encoding="utf-8").split("\n")
    fixed_logs = [f"{fkey_dir}/{run['run_id']}.jsonl" for run, line in zip(fkey_runs, builds)
                  if line.strip().endswith(" build fixed")]
    fkey_fault = next(json.loads(line)["data"] for line in (root / fkey_dir / "frames.jsonl").read_text().splitlines()
                      if json.loads(line)["event"] == "fault")
    values = {
        "table_day": f"{table:.2f}",
        "table_day_6": f"{table:.6f}",
        "wrap_day": f"{wrap:.2f}",
        "wrap_day_6": f"{wrap:.6f}",
        "counted_logs": str(len(counted)),
        "runs_per_case": str(per_case),
        "clean_day": _horizon_day(root, [run["log"] for run in cases["none"]], "counted-3 clean control"),
        "mp_runs": str(len(multi)),
        "mp_per_case": str(_only(set(multi_cases.values()), "counted-mp runs per case")),
        "mqtt_day": f"{mqtt_day:.6f}",
        "mqtt_runs": str(_only({len(bug), len(fixed_release)}, "coreMQTT runs per release")),
        "mqtt_horizon": str(_only({last["detail"].get("days")}, "coreMQTT v2.3.0 horizon")),
        "coverage_rows": str(len(statuses)),
        "coverage_covered": str(statuses.count("COVERED")),
        "coverage_uncovered": str(statuses.count("UNCOVERED")),
        "forecast_runs": str(len(forecast)),
        "forecast_hits": str(sum(1 for run in forecast if run["forecast"]["hit"])),
        "fkey_day": pressed[1],
        "fkey_fault_day": f"{fkey_fault['virtual_day']:.6f}",
        "fkey_horizon": _horizon_day(root, fixed_logs, "F-key bench fixed run"),
    }
    for run in forecast:
        values[f"forecast_seed_{run['seed']}"] = (f"seed {run['seed']}: failure day {run['failure_day']} inside "
                                                  f"[{run['forecast']['low']}, {run['forecast']['high']}]")
    return values


# Each headline claim, as the words around its number. {key} is a value of headline_values().
# Keep each phrase short: just enough words to say which number it is.
HEADLINES: dict[str, list[str]] = {
    "README.md": [
        "fail on virtual days {table_day} and {wrap_day}.",
        "lets you check {counted_logs} guest logs",
        "fails on virtual day {table_day_6} with its alarm-table defect and on day {wrap_day_6} with its counter-wrap defect",
        "reaches virtual day {clean_day} without failure",
        "the same normalized event hash in {runs_per_case} of {runs_per_case} runs",
        "`evidence/counted-mp/` ({mp_runs} runs",
        "broke keep-alive at virtual day {mqtt_day} of uptime in {mqtt_runs} of {mqtt_runs} runs",
        "ran to day {mqtt_horizon} in {mqtt_runs} of {mqtt_runs}",
        "`docs/coverage.json` has {coverage_rows} rows. {coverage_covered} are COVERED",
        "{coverage_uncovered} are UNCOVERED",
        "inside its 95% interval, {forecast_hits} of {forecast_runs}",
        "accepted the bench token at virtual day {fkey_day} (200)",
        "fault occurred on virtual day {fkey_fault_day}",
        "The fixed build reached virtual day {fkey_horizon} with `NO_FAILURE`",
    ],
    "JUDGES.md": [
        "fail on virtual days {table_day} and {wrap_day}.",
        "lets you check {counted_logs} guest logs",
        "broke keep-alive at virtual day {mqtt_day} of uptime in {mqtt_runs} of {mqtt_runs} runs",
        "ran to day {mqtt_horizon} in {mqtt_runs} of {mqtt_runs}",
        "The {counted_logs} logs cover two planted defects",
        "Each clean run reaches virtual day {clean_day} without failure",
        "The {runs_per_case} runs per case must have the same normalized event hash",
        "table {runs_per_case}/{runs_per_case} in window",
        "wrap {runs_per_case}/{runs_per_case} in window",
        "{mp_runs} counted runs, {mp_per_case} per case",
        "mqtt-v2.2.0: {mqtt_runs} runs, 1 hash(es), failure day [{mqtt_day}]: PASS",
        "{coverage_rows} rows. Each of the {coverage_covered} COVERED rows",
        "coverage: checked {coverage_rows} wrapper row(s), {coverage_covered} COVERED: PASS",
        "lists {coverage_rows} entries. {coverage_covered} clock, timer and wait calls are tested and pass on QNX 8.0. "
        "The other {coverage_uncovered} entries are listed as not supported.",
        "{forecast_seed_20000}: PASS",
        "{forecast_seed_20001}: PASS",
        "{forecast_seed_20002}: PASS",
        "{forecast_seed_20003}: PASS",
        "{forecast_seed_20004}: PASS",
        "accepted the bench token at virtual day {fkey_day} (200)",
        "came later, on virtual day {fkey_fault_day}.",
        "The fixed build reached virtual day {fkey_horizon} with `NO_FAILURE`",
    ],
    "index.html": [
        "Broke on virtual day {mqtt_day} in {mqtt_runs} of {mqtt_runs} runs",
        "reached virtual day {mqtt_horizon} in {mqtt_runs} of {mqtt_runs} runs.",
    ],
    "judge.html": [
        "rebuilds all {counted_logs} counted logs",
        "{runs_per_case} of {runs_per_case} PASS on each card",
        "that build runs to virtual day {fkey_horizon}.",
        "the green card at virtual day {fkey_horizon}.",
    ],
    "evidence.html": [
        "{counted_logs} counted runs on the QNX 8.0 guest",
        "Counted: {mp_runs} runs, {mp_per_case} per case",
        "one event hash in {mp_per_case} of {mp_per_case} runs",
        "each set to run to virtual day {mqtt_horizon}.",
        "v2.2.0 failed at virtual day {mqtt_day} in {mqtt_runs} of {mqtt_runs} runs",
        "reached day {mqtt_horizon} in {mqtt_runs} of {mqtt_runs}.",
        "{coverage_rows} entries",
        "<dd>{coverage_covered} rows.",
        "<dd>{coverage_uncovered} rows, each with its reason.",
        "In the {counted_logs} counted ventd runs",
    ],
    "panel.html": [
        "ran to virtual day {fkey_horizon}.",
    ],
}
# A 2-decimal failure day in the 170s or 240s, or a horizon in the 3,600s, must be the evidence's own value.
STRAY = (
    (re.compile(r"(?<![\d.,])1[67]\d\.\d{2}(?![\d])"), "table_day"),
    (re.compile(r"(?<![\d.,])24\d\.\d{2}(?![\d])"), "wrap_day"),
    (re.compile(r"(?<![\d.,])3,6\d\d(?![\d,])"), "clean_day"),
)
PAGES = ("index.html", "judge.html", "evidence.html", "panel.html")


def check_headlines(root: Path = ROOT, pages: Path | None = None, texts: dict[str, str] | None = None) -> bool:
    """Checks README.md, JUDGES.md and the site pages. texts replaces a file's text, for tests."""
    values = headline_values(root)
    pages = pages or root / "web/site"
    files = {"README.md": root / "README.md", "JUDGES.md": root / "JUDGES.md"}
    files.update({page: pages / page for page in PAGES})
    errors = count = 0
    for name, path in files.items():
        text = (texts or {}).get(name)
        if text is None:
            text = path.read_text(encoding="utf-8")
        for phrase in HEADLINES.get(name, []):
            count += 1
            expected = phrase.format(**values)
            if expected not in text:
                print(f"{name}: expected the evidence's numbers in: {expected!r}")
                errors += 1
        # Only the words a reader sees: tag attributes (SVG coordinates) are blanked, newlines kept.
        prose = re.sub(r"<[^>]*>", lambda tag: re.sub(r"[^\n]", " ", tag[0]), text) if path.suffix == ".html" else text
        for pattern, key in STRAY:
            for match in pattern.finditer(prose):
                if match[0] != values[key]:
                    line = text.count("\n", 0, match.start()) + 1
                    print(f"{name}:{line}: {match[0]!r} is not the evidence's {key} {values[key]!r}")
                    errors += 1
    if count == 0:
        print("numbers: no headline phrase was checked")
        return False
    print(f"numbers: checked {count} headline phrase(s) in {len(files)} file(s), {errors} error(s)")
    return errors == 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--list", action="store_true")
    action.add_argument("--check", action="store_true")
    action.add_argument("--headlines", action="store_true",
                        help="check the headline numbers in README.md, JUDGES.md and the site pages")
    parser.add_argument("--pages", type=Path, help="site pages to check with --headlines (default web/site)")
    args = parser.parse_args()
    try:
        if args.list:
            for key, value in sorted(published_values().items()):
                print(f"{key}={value}")
            return 0
        if args.headlines:
            pages = args.pages.resolve() if args.pages else None
            return 0 if check_headlines(ROOT, pages) else 1
        return 0 if check(ROOT) else 1
    except (OSError, ValueError) as error:
        print(f"numbers: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
