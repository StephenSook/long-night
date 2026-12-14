#!/usr/bin/env python3
"""Negative controls for the twin bench's fault-card and slog2 checks.

    python3 -I tests/guest/output_controls.py card  <bench folder> --evidence-dir DIR
    python3 -I tests/guest/output_controls.py slog2 <bench folder> --evidence-dir DIR

The bench folder is a committed twin bench run with the F key
(evidence/<folder>/twin-fkey-panel-<UTC>/ and its runs.json one level up).
The checks are the bench's own (tests/guest/bench.py card_checks,
slog2_checks, slog2_swap_check, slog2_horizon_check), run on the recorded
output, never a copy of them.

green  the recorded output, untouched: every check passes, and each result
       equals the one the bench itself recorded in runs.json for that run.
red    one piece taken out of the recorded output at a time (the event hash
       from the fault frames, the forecast from the card, one of slog2's
       required lines): the check that reads that piece must fail, and the
       others must still pass, so each check is shown to catch its own
       absence.

Nothing runs on the guest. The result (inputs with their SHA-256, each control
and every check's result) goes to DIR/result.json; DIR is a new folder directly
under evidence/.

Exit status: 0 when the green and every red ended as expected, 1 otherwise,
2 when the inputs could not be read.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests" / "guest"))

from engine.run_counted import git  # noqa: E402
from bench import (card_checks, counted_hash, footer, local_forecast, slog2_checks,  # noqa: E402
                   slog2_horizon_check, slog2_swap_check)

# slog2 lines a check needs, each taken out alone in a red control.
SLOG2_PIECES = [
    "ready: /dev/warp attached",
    "member slot 0 joined",
    'logged fail {"reason":"table"}',
    "run ended: outcome FAIL_DETECTED",
    "ready: pid",
    "rt copy heartbeat FRESH -> STALE",
    "refused a hello from pid",
    "swap: the aged copy's next start runs the fixed build",
    "logged horizon",
    "run ended: outcome NO_FAILURE",
]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(folder: Path) -> dict:
    frames = [json.loads(line) for line in (folder / "frames.jsonl").read_text().splitlines() if line.strip()]
    first = sorted(folder.glob("bench-aged-1-*.jsonl"))
    forecast = sorted(folder.glob("forecast-bench-aged-1-*.json"))
    if len(first) != 1 or len(forecast) != 1:
        raise SystemExit(f"output_controls: {folder} needs one first aged log and its forecast")
    runs = json.loads((folder.parent / "runs.json").read_text())["runs"]
    record = [r for r in runs if r["run_id"] == folder.name]
    if len(record) != 1 or not record[0].get("fkey"):
        raise SystemExit(f"output_controls: {folder.name} is not one F-key run in {folder.parent / 'runs.json'}")
    return {
        "faults": [f["data"] for f in frames if f["event"] == "fault"],
        "first_footer": footer(first[0].read_text()),
        "forecast_record": json.loads(forecast[0].read_text()),
        "local": local_forecast(first[0]),
        "table_hash": counted_hash("table"),
        "slog2": (folder / "slog2.txt").read_text(),
        "recorded": {c["name"]: c["pass"] for c in record[0]["checks"]},
        "inputs": {p.relative_to(ROOT).as_posix(): sha(p)
                   for p in (folder / "frames.jsonl", first[0], forecast[0], folder / "slog2.txt",
                             folder.parent / "runs.json")},
    }


def card_all(d: dict) -> list[tuple[str, bool]]:
    return card_checks(d["faults"], d["first_footer"], d["table_hash"], d["forecast_record"], d["local"])


def slog2_all(text: str, dropped: int = 0) -> list[tuple[str, bool]]:
    return [*slog2_checks(text, dropped), slog2_swap_check(text), slog2_horizon_check(text)]


def control(name: str, results: list[tuple[str, bool]], must_fail: set[str]) -> dict:
    failed = {n for n, ok in results if not ok}
    return {"control": name, "must_fail": sorted(must_fail), "failed": sorted(failed),
            "checks": [{"name": n, "pass": ok} for n, ok in results],
            "as_expected": failed == must_fail}


def run(kind: str, d: dict) -> list[dict]:
    out = []
    if kind == "card":
        green = card_all(d)
        out.append(control("green: the recorded fault frames", green, set()))
        hash_name, _, forecast_name = (n for n, _ in green)
        no_hash = dict(d, faults=[{k: v for k, v in f.items() if k != "receipt_sha256"} for f in d["faults"]])
        out.append(control("red: the event hash taken out of every fault frame", card_all(no_hash), {hash_name}))
        no_forecast = dict(d, faults=[*d["faults"][:-1], {k: v for k, v in d["faults"][-1].items()
                                                           if k != "forecast_interval"}] if d["faults"] else [])
        out.append(control("red: the forecast taken out of the card (the last fault frame)",
                           card_all(no_forecast), {forecast_name}))
        no_card = dict(d, faults=[])
        out.append(control("red: no fault frame at all", card_all(no_card), {hash_name, forecast_name}))
        green_names = dict(green)
    else:
        green = slog2_all(d["slog2"])
        out.append(control("green: the recorded slog2 lines", green, set()))
        for piece in SLOG2_PIECES:
            text = "\n".join(ln for ln in d["slog2"].splitlines() if piece not in ln) + "\n"
            # The control holds when exactly the check that reads this piece fails.
            out.append(control(f"red: slog2 without its line(s) holding {piece!r}", slog2_all(text), NEEDS[piece]))
        out.append(control("red: one slog2 line could not be made public (dropped = 1)",
                           slog2_all(d["slog2"], dropped=1), {green[0][0]}))
        green_names = dict(green)
    for name, ok in green_names.items():
        if d["recorded"].get(name) != ok:
            out[0]["as_expected"] = False
            out[0].setdefault("differs_from_bench", []).append(name)
    return out


# Which slog2 check reads each piece (the check's name), from bench.py's own wording.
WARPD = "slog2 holds warpd's own lines: ready, joined, the fail, the run's end"
LNWATCH = "slog2 holds lnwatch's own lines: ready and the real-time ring going STALE"
REFUSED = "slog2 shows warpd refusing the outside process"
SWAP = "slog2 shows warpd recording the swap for the next start"
HORIZON = "slog2 shows the fixed run reaching its horizon"
NEEDS = {
    "ready: /dev/warp attached": {WARPD},
    "member slot 0 joined": {WARPD},
    'logged fail {"reason":"table"}': {WARPD},
    "run ended: outcome FAIL_DETECTED": {WARPD},
    "ready: pid": {LNWATCH},
    "rt copy heartbeat FRESH -> STALE": {LNWATCH},
    "refused a hello from pid": {REFUSED},
    "swap: the aged copy's next start runs the fixed build": {SWAP},
    "logged horizon": {HORIZON},
    "run ended: outcome NO_FAILURE": {HORIZON},
}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", choices=["card", "slog2"])
    ap.add_argument("bench", type=Path, help="a committed twin-fkey-panel-<UTC> folder")
    ap.add_argument("--evidence-dir", type=Path, required=True, metavar="DIR")
    args = ap.parse_args(argv)
    out_dir = args.evidence_dir.resolve()
    if out_dir.parent != (ROOT / "evidence").resolve() or out_dir.exists():
        ap.error("--evidence-dir must be a new folder directly under evidence/")
    folder = args.bench.resolve()
    if git("ls-files", "--", folder.relative_to(ROOT).as_posix()) == "":
        print("output_controls: the bench folder must be committed", file=sys.stderr)
        return 2
    d = load(folder)
    if d["local"] is None or not d["first_footer"] or not d["faults"]:
        print("output_controls: the recorded bench lacks a footer, a fault frame or a forecast", file=sys.stderr)
        return 2
    controls = run(args.kind, d)
    for c in controls:
        print(f"{'PASS' if c['as_expected'] else 'FAIL'} {c['control']}: failed {c['failed'] or 'none'}")
    rc = 0 if controls and all(c["as_expected"] for c in controls) else 1
    out_dir.mkdir()
    (out_dir / "result.json").write_text(json.dumps({
        "kind": args.kind, "code_sha": git("rev-parse", "HEAD"), "bench": folder.relative_to(ROOT).as_posix(),
        "inputs_sha256": d["inputs"], "controls": controls, "rc": rc,
        "about": "The bench's own checks (tests/guest/bench.py) run on its recorded output, then with one piece "
                 "taken out at a time. Nothing ran on the guest for this file.",
    }, indent=1, sort_keys=True) + "\n")
    print(f"evidence: {out_dir.relative_to(ROOT).as_posix()} rc={rc}")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
