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

After recording, while the bench still runs, it records LN-T3 as a real
terminal session (macOS `script -r`): the guest wrapper runs uname -a and
pidin for lnwatch, both ventd copies, warpd and lnbridge on the guest's serial
console, and tools/script_rec.py renders the recording at 2x with the times it
was recorded with, under the label "Serial console of the QNX guest, through
the guest wrapper".

Writes to <out> (private, git-ignored media): frames/*.png, take.mkv
(lossless FFV1), marks.json (capture offsets, private), ln-t3.script (the raw
recording, whose record times are a wall clock) and ln-t3-terminal/ (its
frames and take.mkv). Writes the evidence for the repo to
evidence/film/<take_id>/: the bridge's state frames in order and the other
frame kinds seen (as bench.py commits them), SLM's log, the start and exit
records, both pidin listings, the LN-T3 output and the recording's SHA-256.

Needs Python Playwright (run with a venv that has it) and ffmpeg.
Usage: <venv>/bin/python tests/guest/film_take_ln.py <site-dist> <out> [--hold S]
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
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

# By path, never by putting tools/ on sys.path: tools/numbers.py would shadow
# the standard library's numbers module (decimal then fails to import, and
# Pillow can no longer save a PNG).
_spec = importlib.util.spec_from_file_location("script_rec", ROOT / "tools" / "script_rec.py")
SR = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(SR)

WEB_PORT = 4193
PIDIN = "sudo -n pidin -p ventd -F '%a %b %N %p'"
T3 = "uname -a; sudo -n pidin -F '%a %b %N %p %J' | grep -E '^ +pid |lnwatch|ventd|warpd|lnbridge'"
T3_ARGV = ["python3", "-I", "tools/guest.py", "run", "--", T3]
assert '"' not in T3
T3_LINE = f'python3 -I tools/guest.py run -- "{T3}"'  # the same command as a shell line
T3_LABEL = "Serial console of the QNX guest, through the guest wrapper"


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
            # LN-T3 while the bench still runs, as a recorded terminal session:
            # `script -r` runs the guest wrapper in a pseudo-terminal and keeps each
            # output chunk with its time. stdin stays an open pipe, so no EOF (^D)
            # reaches the session.
            mark("LN-T3 terminal recording starts")
            term = subprocess.Popen(["script", "-q", "-r", str(out / "ln-t3.script"), *T3_ARGV], cwd=ROOT,
                                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                t3_rc = term.wait(timeout=240)
            except subprocess.TimeoutExpired:
                term.kill()
                t3_rc = term.wait()
            term.stdin.close()
            mark("LN-T3 terminal recording ends", exit_status=t3_rc)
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
    (out / "marks.json").write_text(json.dumps(marks, indent=1) + "\n")

    # LN-T3: the raw recording stays private (its record times are a wall clock);
    # the repo gets its SHA-256, the argv, the exit status and the decoded output.
    raw = (out / "ln-t3.script").read_bytes()
    (evidence / "ln-t3.txt").write_text(SR.text(SR.parse(raw)))
    (evidence / "ln-t3-terminal.json").write_text(json.dumps({
        "recording": "macOS script -r, kept with the private captures",
        "recording_sha256": hashlib.sha256(raw).hexdigest(),
        "argv": T3_ARGV,
        "exit_status": t3_rc,
        "label": T3_LABEL,
    }, indent=1) + "\n")
    t3_enc = SR.render(out / "ln-t3.script", out / "ln-t3-terminal", T3_LINE, T3_LABEL, hold=4.0)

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
    print(f"LN-T3 terminal: exit {t3_rc}, render rc {t3_enc}")
    return 0 if enc.returncode == 0 and t3_rc == 0 and t3_enc == 0 and not left else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
