#!/usr/bin/env python3
"""Copy recorded twin-bench frames into one file the panel can replay.

`web/site/benches.json` lists the benches, in the order the panel offers
them; the first is the default. To add a bench, add one entry there and
run this script. Each entry names its folder under evidence/, a title,
optional small text records to show beside the replay, and optionally the
receipts file that holds the bench's checks.

The frames are copied as recorded. Only state frames are kept: hello,
twin, fault and watchdog. A guest date frame is refused, so no public page
can pair a real date with a virtual day. Breath samples and heartbeats are
not state, and the benches did not save them.

With --check it writes nothing and fails if the committed file differs.

Run from the repository root:

    python3 -m web.site.scripts.bench_evidence
    python3 -m web.site.scripts.bench_evidence --check
"""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "web/site/benches.json"
OUTPUT = ROOT / "web/site/public/evidence/bench/index.json"
FORMAT = "longnight-site-bench/1"
STATE = ("hello", "twin", "fault", "watchdog")
DROPPED = ("breath", "heartbeat")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*")
RECORD_LIMIT = 4096


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_frames(path: Path) -> list[dict]:
    frames = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        frame = json.loads(line)
        if set(frame) != {"event", "data"} or not isinstance(frame["data"], dict):
            raise ValueError(f"{path}:{number}: expected an event and its data")
        kind = frame["event"]
        if kind == "date":
            raise ValueError(f"{path}:{number}: a guest date frame may not be published")
        if kind in DROPPED:
            continue
        if kind not in STATE:
            raise ValueError(f"{path}:{number}: unknown frame kind {kind!r}")
        frames.append({"event": kind, "data": frame["data"]})
    if not frames or frames[0]["event"] != "hello" or sum(f["event"] == "hello" for f in frames) != 1:
        raise ValueError(f"{path}: expected exactly one hello, first")
    if not str(frames[0]["data"].get("guest_uname", "")).startswith("QNX "):
        raise ValueError(f"{path}: hello does not name a QNX guest")
    return frames


def build(config: Path = CONFIG, root: Path = ROOT) -> bytes:
    benches = []
    seen = set()
    for entry in json.loads(config.read_text(encoding="utf-8")):
        bench_id = entry["id"]
        if not ID.fullmatch(bench_id) or bench_id in seen:
            raise ValueError(f"bad or repeated bench id {bench_id!r}")
        seen.add(bench_id)
        folder = root / entry["dir"]
        if folder.name != bench_id or "evidence" not in folder.relative_to(root).parts[:1]:
            raise ValueError(f"{bench_id}: dir must be its own folder under evidence/")
        frames_path = folder / "frames.jsonl"
        bench = {
            "id": bench_id,
            "title": entry["title"],
            "source": frames_path.relative_to(root).as_posix(),
            "frames_sha256": sha256(frames_path.read_bytes()),
            "frames": read_frames(frames_path),
            "records": [],
        }
        for name in entry.get("records", []):
            data = (folder / name).read_bytes()
            if len(data) > RECORD_LIMIT:
                raise ValueError(f"{bench_id}/{name}: too large for a side record")
            bench["records"].append({
                "name": name,
                "source": (folder / name).relative_to(root).as_posix(),
                "text": data.decode("utf-8"),
            })
        if "receipts" in entry:
            receipts = json.loads((root / entry["receipts"]).read_text(encoding="utf-8"))["runs"]
            rows = [row for row in receipts if row["run_id"] == bench_id]
            if len(rows) != 1:
                raise ValueError(f"{bench_id}: expected one receipt in {entry['receipts']}")
            bench["checks"] = {
                "source": entry["receipts"],
                "rc": rows[0]["rc"],
                "list": [{"name": check["name"], "pass": bool(check["pass"])} for check in rows[0]["checks"]],
            }
        benches.append(bench)
    if not benches:
        raise ValueError("benches.json lists no bench")
    index = {
        "format": FORMAT,
        "about": "State frames of recorded twin benches on the QNX guest, copied as recorded. "
                 "Written by web/site/scripts/bench_evidence.py from web/site/benches.json; do not edit by hand.",
        "benches": benches,
    }
    return (json.dumps(index, indent=1) + "\n").encode("utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="write nothing; fail if the committed file is stale")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    try:
        data = build()
    except (OSError, ValueError, KeyError) as error:
        print(f"bench_evidence: FAIL {error}", file=sys.stderr)
        return 1
    if args.check:
        if not args.output.is_file() or args.output.read_bytes() != data:
            print("bench_evidence: STALE. Run python3 -m web.site.scripts.bench_evidence from the repository root.",
                  file=sys.stderr)
            return 1
        print(f"bench_evidence: {args.output.name} matches the benches in web/site/benches.json")
        return 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(data)
    print(f"bench_evidence: wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
