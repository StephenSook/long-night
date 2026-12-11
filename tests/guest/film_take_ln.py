#!/usr/bin/env python3
"""LN-T1: the twin panel against the live bridge, recorded losslessly (film take).

Runs the bench (tests/guest/bench.py: SLM, the twins, lnwatch, lnbridge) and,
once the aged copy is already running, records the panel page (web/site's
built panel.html, served locally, pointed at the live bridge on
127.0.0.1:8091) as a sequence of PNG frames from a headless Chromium at 2x
scale, until the aged copy has failed, stopped and come back with
restarts 1, plus a hold. `pidin` for both ventd processes is read on the
guest just after recording starts and again after the restart.

The recording never starts at the aged copy's start, so no real duration
from start to failure can be read off it. The panel's guest date (a real
clock) is hidden in every frame. Nothing on screen shows a timing.

After recording, while the bench still runs, it reads LN-T3 on the guest:
uname -a and pidin for lnwatch, ventd and warpd.

Writes to <out> (private, git-ignored media): frames/*.png, take.mkv
(lossless FFV1), marks.json (capture offsets, private). Writes the
evidence for the repo to evidence/film/<take_id>/: the bridge's state frames
in order and the other frame kinds seen (as bench.py commits them), SLM's
log, the start and exit records, and both pidin listings.

Needs Python Playwright (run with a venv that has it) and ffmpeg.
Usage: <venv>/bin/python tests/guest/film_take_ln.py <site-dist> <out> [--hold S]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "guest"))
sys.path.insert(0, str(ROOT))

import bench as B  # noqa: E402
from engine.run_counted import git, guest  # noqa: E402

WEB_PORT = 4193
PIDIN = "sudo -n pidin -p ventd -F '%a %b %N %p'"


def aged_running(frames) -> bool:
    return sum(1 for e, d, _ in frames if e == "breath" and d["twin"] == "aged") >= 5


def main(argv: list[str]) -> int:
    from playwright.sync_api import sync_playwright

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dist", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--hold", type=float, default=10.0)
    args = ap.parse_args(argv)
    take_id = "ln-t1-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = args.out.resolve() / take_id
    (out / "frames").mkdir(parents=True)
    evidence = ROOT / "evidence" / "film" / take_id
    evidence.mkdir(parents=True)

    code_sha = git("rev-parse", "HEAD")
    web = subprocess.Popen([sys.executable, "-m", "http.server", str(WEB_PORT), "--bind", "127.0.0.1",
                            "--directory", str(args.dist.resolve())],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    marks: list[dict] = []
    t0 = time.monotonic()

    def mark(name: str, **extra):
        marks.append({"name": name, "t": round(time.monotonic() - t0, 3), **extra})

    with B.bench_lock():
        B.setup(code_sha)
        B.start()
        stream = B.Stream(600)
        listings: dict[str, str] = {}
        try:
            # Wait for the aged copy to be well under way before recording.
            stream.until(aged_running, 300)
            done = threading.Event()
            back = threading.Event()

            def read():
                stream.until(B.aged_back, 300)
                back.set()
                done.wait()

            reader = threading.Thread(target=read, daemon=True)
            reader.start()
            with sync_playwright() as p:
                browser = p.chromium.launch()
                # Tall enough that both twins, the failure card and the watchdog fit in
                # one frame (2560 x 2400 pixels); the film crops as it needs.
                page = browser.new_page(viewport={"width": 1280, "height": 1200}, device_scale_factor=2)
                page.goto(f"http://127.0.0.1:{WEB_PORT}/panel.html", wait_until="domcontentloaded")
                # The guest date is a real clock: hidden in every frame of the film.
                page.add_style_tag(content=".panel-footer > div:first-child { visibility: hidden !important; }")
                page.wait_for_selector("#stream-state[data-state='LIVE']", timeout=15000)
                page.wait_for_timeout(1500)
                n = 0
                t_rec = time.monotonic()
                mark("recording starts")

                def shot():
                    nonlocal n
                    page.screenshot(path=str(out / "frames" / f"{n:05d}.png"))
                    marks.append({"name": "frame", "n": n, "t": round(time.monotonic() - t0, 3)})
                    n += 1

                before = {}

                def pidin(key):
                    rc, text = B.sh(PIDIN)
                    before[key] = text

                t_before = threading.Thread(target=pidin, args=("before",))
                t_before.start()
                mark("pidin before (guest command sent)")
                while not back.is_set() and time.monotonic() - t_rec < 300:
                    shot()
                mark("aged copy back with restarts 1")
                t_before.join()
                t_after = threading.Thread(target=pidin, args=("after",))
                t_after.start()
                mark("pidin after (guest command sent)")
                hold_until = time.monotonic() + args.hold
                while time.monotonic() < hold_until:
                    shot()
                mark("recording ends")
                t_after.join()
                listings = before
                browser.close()
            # LN-T3 while the bench still runs: uname and the placement in pidin.
            rc, t3 = B.sh("uname -a; for n in lnwatch ventd warpd; do sudo -n pidin -p $n -F '%a %b %N %p'; done")
            listings["t3"] = t3
            done.set()
        finally:
            stream.close()
            left = B.stop()
            web.terminate()
            web.wait()

    for name in ("slm.log", "aged.exits", "aged.starts", "rt.starts"):
        guest("pull", f"{B.B}/{name}", str(evidence / name))
    B.write_public_frames(evidence, stream.frames, {})
    (evidence / "snapshot.json").unlink(missing_ok=True)
    (evidence / "pidin-before.txt").write_text(listings.get("before", ""))
    (evidence / "pidin-after.txt").write_text(listings.get("after", ""))
    (evidence / "ln-t3.txt").write_text(listings.get("t3", ""))
    (out / "marks.json").write_text(json.dumps(marks, indent=1) + "\n")

    # Lossless video from the frames, each shown for as long as it was on screen.
    frames = [m for m in marks if m["name"] == "frame"]
    lines = []
    for i, fr in enumerate(frames):
        dur = (frames[i + 1]["t"] - fr["t"]) if i + 1 < len(frames) else 0.1
        lines += [f"file 'frames/{fr['n']:05d}.png'", f"duration {dur:.3f}"]
    lines.append(f"file 'frames/{frames[-1]['n']:05d}.png'")
    (out / "concat.txt").write_text("\n".join(lines) + "\n")
    enc = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
                          "-i", "concat.txt", "-c:v", "ffv1", "-level", "3", "-pix_fmt", "bgr0",
                          "-fps_mode", "vfr", "take.mkv"], cwd=out)
    twins = [d for e, d, _ in stream.frames if e == "twin"]
    aged = [d for d in twins if d["twin"] == "aged"]
    rt = [d for d in twins if d["twin"] == "rt"]
    print(f"take: {out} ({len(frames)} frames, ffmpeg rc {enc.returncode})")
    print(f"evidence: {evidence.relative_to(ROOT)}")
    print("aged restarts seen:", sorted({d['restarts'] for d in aged}), "rt restarts seen:",
          sorted({d['restarts'] for d in rt}), "left running:", left)
    return 0 if enc.returncode == 0 and not left else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
