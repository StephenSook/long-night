#!/usr/bin/env python3
"""Record the live twin panel and the guest console for LN-T6.

Use a Python environment with Playwright and Pillow. The recording needs
ffmpeg and macOS script. Keep the frames and raw recordings in a private
output folder. The take record goes to evidence/film/<take_id>/.

The script starts `tests/guest/bench.py --wait-for-f SECONDS` and opens the
built panel in a Chromium window. It uses the panel's Setup form to connect
to the live bridge. It hides the guest date and replaces the day in the F
request line with "day hidden". Nothing else on the page changes. The script fills the token
field from .private/bench/swap-token without printing or logging the token.
It moves focus out of the field. Frames start once the bench
says both copies are ALIVE and the panel shows LIVE with both cards ALIVE.

  --plan a   prints READY. A person clicks the panel's dark background and
             presses F once. The script waits for the request line.
  --plan b   the script presses F itself (take.json: "pressed by the harness").

Before the first frame the take checks that both cards show Restarts 0. If
either copy has already restarted (its first run ended before recording, as
when warpd voided the aged copy's first run "no admitted process joined",
docs/lanes/ln-bench-void.md), it records nothing, says why and exits 1. On
any early exit it stops the bench with SIGINT, so the bench's own teardown
stops SLM on the guest. --bench-evidence-dir DIR passes --evidence-dir DIR to
the bench (a new folder directly under evidence/), so repeats leave
evidence/fkey-panel/ as it is.
Frames continue through the request line, the fault card, the restart and the
"Restarted on the fixed build" line, plus --hold seconds (default 5). The
window ends at once, without that frame, if the watchdog leaves the state it
showed at the start or the real-time card changes (the bench's own later
steps stop the watchdog and pause the real-time copy). Then, once the bench
has resumed both (watchdog DOWN then UP, then the real-time line still and
moving again, or 60 s after the watchdog's return), the script records the
serial console for LN-T3b while the bench is still running. The script saves
the bench exit code and evidence path in take.json. Exit 0 when F was requested, the
restart line was recorded, the window ended at the hold or at the bench's next
step, LN-T3b and the encodes succeeded, and the bench exited 0.

--viewport WxH and --scale S set the window's size in CSS pixels and the
device scale (default 1280x1800 at 2, a portrait page). For a landscape film
frame, --scroll-to SELECTOR scrolls the page once, before the first frame, so
that element's top sits --scroll-margin CSS pixels below the top of the window
without changing the page. Each frame's states.jsonl row
records the scroll position and where the stream row, the F block, the two
cards and the fault card (or the line that holds its place) sit in the window,
to check that nothing the film needs was outside the frame.

Usage: <venv>/bin/python -I tests/guest/film_take_ln.py <site-dist> <out> [--take ln-t6] --plan a|b
       [--hold S] [--wait-for-f S] [--bench-evidence-dir DIR]
       [--viewport WxH] [--scale S] [--scroll-to SELECTOR [--scroll-margin PX]]
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "guest"))
sys.path.insert(0, str(ROOT))

import bench as B  # noqa: E402
from engine.run_counted import git  # noqa: E402

# By path, never by putting tools/ on sys.path: tools/numbers.py would shadow
# the standard library's numbers module (decimal then fails to import, and
# Pillow can no longer save a PNG).
_spec = importlib.util.spec_from_file_location("script_rec", ROOT / "tools" / "script_rec.py")
SR = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(SR)

WEB_PORT = 4193
# LN-T6's default window height (--viewport): tall enough for the F block's two lines, both cards,
# the fault card and the watchdog in one portrait frame (each frame's states.jsonl row records the
# page height and where those parts sit, to check nothing was cut).
VIEW_H = 1800
T3 = "uname -a; sudo -n pidin -F '%a %b %N %p %J' | grep -E '^ +pid |lnwatch|ventd|warpd|lnbridge'"
T3_ARGV = ["python3", "-I", "tools/guest.py", "run", "--", T3]
assert '"' not in T3
T3_LINE = f'python3 -I tools/guest.py run -- "{T3}"'  # the same command as a shell line
T3_LABEL = "Serial console of the QNX guest, through the guest wrapper"


# LN-T6's two page rules. Installed before the page's own scripts run, when the document may
# have no element yet: the observer is set up first and adds the style once there is a place
# for it. A MutationObserver callback runs before the next paint, so the request line's figure
# is never drawn. window.__lnFilmRules lets the recorder check the rules are in place.
PAGE_RULES = r"""
(() => {
  const fix = () => {
    const root = document.head || document.documentElement;
    if (root && !document.getElementById('ln-film-rules')) {
      const style = document.createElement('style');
      style.id = 'ln-film-rules';
      style.textContent = '#guest-date-block { visibility: hidden !important; }';
      root.append(style);
    }
    const line = document.getElementById('fkey-answer');
    if (line && /\bday \d/.test(line.textContent))
      line.textContent = line.textContent.replace(/\bday \d+(?:\.\d+)?/g, 'day hidden');
  };
  new MutationObserver(fix).observe(document, { subtree: true, childList: true, characterData: true });
  fix();
  window.__lnFilmRules = true;
})();
"""
PAGE_RULE_NOTES = [
    "The guest date block (#guest-date-block, a real clock) is hidden in every frame.",
    "In the F block's request line (#fkey-answer) the virtual-day figure is replaced by the words "
    "'day hidden' (\"Requested at virtual day hidden. ...\"). Nothing else on the page is changed.",
]
# What each frame reads from the page, for the take's own checks (never a time).
PAGE_STATE = r"""() => {
  const t = (id) => (document.getElementById(id)?.textContent ?? '').trim();
  const shown = (id) => { const e = document.getElementById(id); return !!e && !e.hidden; };
  const date = document.getElementById('guest-date-block');
  return {
    link: document.getElementById('stream-state')?.dataset.state ?? '', note: t('stream-note'),
    rt: t('rt-state'), rt_pid: t('rt-pid'), rt_restarts: t('rt-restarts'), rt_exe: t('rt-exe'),
    aged: t('aged-state'), aged_pid: t('aged-pid'), aged_restarts: t('aged-restarts'), aged_exe: t('aged-exe'),
    answer: t('fkey-answer'), answer_kind: document.getElementById('fkey-answer')?.dataset.kind ?? '',
    restart: shown('fkey-restart') ? t('fkey-restart') : '',
    fault: shown('panel-fault') ? [t('fault-title'), t('fault-day'), t('fault-hash'),
      shown('fault-press-row') ? 'F pressed: ' + t('fault-press') : ''] : null,
    fault_kicker: shown('panel-fault') ? (document.querySelector('#panel-fault')?.innerText ?? '') : '',
    watchdog: t('panel-watchdog'), rt_line: document.getElementById('rt-line')?.getAttribute('d') ?? '',
    aged_line: document.getElementById('aged-line')?.getAttribute('d') ?? '',
    date_visible: !!date && getComputedStyle(date).visibility !== 'hidden',
    figures: (document.querySelector('main')?.innerText.match(/\b\d+\.\d+\b/g) ?? []),
    // Any "virtual day <number>" in running text (the fault card puts its day on its own line).
    day_text: (document.querySelector('main')?.innerText.match(/virtual day [\d,]+(?:\.\d+)?/gi) ?? []),
    rules: window.__lnFilmRules === true && !!document.getElementById('ln-film-rules'),
    page_h: Math.ceil(document.documentElement.scrollHeight),
    // Where the parts the film needs sit in the window (CSS pixels, top and bottom).
    scroll_y: Math.round(window.scrollY), view_h: window.innerHeight,
    boxes: Object.fromEntries(['stream-status', 'fkey-block', 'rt-twin', 'aged-twin', 'panel-fault', 'fault-wait']
      .map((id) => [id, document.getElementById(id)]).filter(([, e]) => e && !e.hidden)
      .map(([id, e]) => { const b = e.getBoundingClientRect(); return [id, [Math.round(b.top), Math.round(b.bottom)]]; })),
  };
}"""


def wait_line(log: Path, text: str, proc: subprocess.Popen, bound: float) -> bool:
    end = time.monotonic() + bound
    while time.monotonic() < end and proc.poll() is None:
        if text in log.read_text(errors="replace"):
            return True
        time.sleep(0.5)
    return text in log.read_text(errors="replace")


def ln_t6(args) -> int:
    from playwright.sync_api import sync_playwright

    take_id = "ln-t6-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = args.out.resolve() / take_id
    (out / "frames").mkdir(parents=True)
    evidence = ROOT / "evidence" / "film" / take_id
    evidence.mkdir(parents=True)
    code_sha = git("rev-parse", "HEAD")
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout
    bridge = B.url()
    marks: list[dict] = []
    states: list[dict] = []
    t0 = time.monotonic()

    def mark(name: str, **extra):
        marks.append({"name": name, "t": round(time.monotonic() - t0, 3), **extra})

    web = subprocess.Popen([sys.executable, "-m", "http.server", str(WEB_PORT), "--bind", "127.0.0.1",
                            "--directory", str(args.dist.resolve())],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    bench_log = out / "bench.log"
    bench_args = ["--wait-for-f", f"{args.wait_for_f:g}"]
    if args.bench_evidence_dir is not None:
        bench_args += ["--evidence-dir", str(args.bench_evidence_dir)]
    bench = None
    window = {"ended_by": None, "press": None, "restart_frame": None, "scroll": None}
    t3_rc = None
    try:
        with bench_log.open("w") as log:
            # Its own session: a Ctrl+C at the terminal reaches only this script, which then
            # stops the bench once (SIGINT, below), never twice in the middle of its teardown.
            bench = subprocess.Popen([sys.executable, "-I", str(ROOT / "tests" / "guest" / "bench.py"), *bench_args],
                                     cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     start_new_session=True)
        mark("bench started")
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False)
            ctx = browser.new_context(viewport={"width": args.view_w, "height": args.view_h},
                                      device_scale_factor=args.scale)
            ctx.add_init_script(PAGE_RULES)
            page = ctx.new_page()
            # Replay first, so the page never opens the default bridge (another guest's port),
            # then the panel's own Setup form points it at this bench's bridge.
            page.goto(f"http://127.0.0.1:{WEB_PORT}/panel.html?source=replay", wait_until="load")
            if not wait_line(bench_log, "bench: both copies ALIVE; waiting", bench, 1500):
                print("ln-t6: the bench never said both copies are ALIVE (see bench.log)")
                return 1
            mark("bench: both copies ALIVE")
            page.locator("#panel-setup summary").click()
            page.locator("#bridge-address").fill(bridge)
            page.locator("#bridge-form button").click()
            page.wait_for_selector("#stream-state[data-state='LIVE']", timeout=30000)
            page.wait_for_selector("#fkey-press:not([disabled])", timeout=30000)
            page.wait_for_function("() => ['rt-state', 'aged-state'].every((id) => "
                                   "document.getElementById(id)?.textContent.trim() === 'ALIVE')", timeout=60000)
            # The window ends when the watchdog leaves its state, so it must have reported first.
            page.wait_for_function("() => document.getElementById('panel-watchdog')?.textContent.trim() === "
                                   "'Watchdog UP'", timeout=60000)
            if not page.evaluate("() => window.__lnFilmRules === true && !!document.getElementById('ln-film-rules')"):
                print("ln-t6: the page rules are not in place; not recording")
                return 1
            page.locator("#fkey-token").fill(B.token())
            page.evaluate("() => document.activeElement && document.activeElement.blur()")
            if args.scroll_to:
                # Once, before the first frame: the window's view moves, the page does not change.
                scrolled = page.evaluate("([sel, margin]) => { const e = document.querySelector(sel); if (!e) return null; "
                                         "window.scrollTo(0, Math.max(0, e.getBoundingClientRect().top + window.scrollY "
                                         "- margin)); return Math.round(window.scrollY); }",
                                         [args.scroll_to, args.scroll_margin])
                if scrolled is None:
                    print(f"ln-t6: {args.scroll_to!r} is not on the page; not recording")
                    return 1
                window["scroll"] = {"to": args.scroll_to, "margin": args.scroll_margin, "scroll_y": scrolled}
                mark("scrolled", scroll_y=scrolled)
            page.wait_for_timeout(1500)
            # Precondition: neither copy has restarted yet. A copy that already shows a restart
            # had its first run end before recording (the window would then start mid-story).
            pre = page.evaluate(PAGE_STATE)
            if (pre["rt_restarts"], pre["aged_restarts"]) != ("0", "0"):
                print(f"ln-t6: not recording: before the first frame the cards show Restarts "
                      f"{pre['rt_restarts']!r} (real-time) and {pre['aged_restarts']!r} (aged), not 0 and 0; "
                      f"a copy's first run ended early (see bench.log and the bench's aged.exits)", flush=True)
                mark("refused: a copy restarted before recording", rt_restarts=pre["rt_restarts"],
                     aged_restarts=pre["aged_restarts"])
                return 1
            n = 0

            def shot() -> dict:
                nonlocal n
                page.screenshot(path=str(out / "frames" / f"{n:05d}.png"))
                st = page.evaluate(PAGE_STATE)
                st["n"] = n
                marks.append({"name": "frame", "n": n, "t": round(time.monotonic() - t0, 3)})
                n += 1
                return st

            mark("recording starts")
            first = shot()
            # The same precondition on the first frame's own state: a restart that arrived between
            # the check above and this frame must not become the window's starting state.
            if ((first["rt_restarts"], first["aged_restarts"]) != ("0", "0") or first["link"] != "LIVE"
                    or (first["rt"], first["aged"]) != ("ALIVE", "ALIVE")):
                print(f"ln-t6: not recording: the first frame shows {first['link']}, real-time {first['rt']} "
                      f"Restarts {first['rt_restarts']!r}, aged {first['aged']} Restarts {first['aged_restarts']!r}, "
                      f"not LIVE with both ALIVE at Restarts 0 (see bench.log)", flush=True)
                mark("refused at the first frame", state={k: first[k] for k in
                                                         ("link", "rt", "rt_restarts", "aged", "aged_restarts")})
                return 1
            states.append(first)
            start_watchdog, start_rt = first["watchdog"], (first["rt"], first["rt_pid"], first["rt_restarts"])
            if args.plan == "a":
                print("READY", flush=True)
            restart_seen = None
            pressed = False
            # The real-time line's normal gap between redraws, for LN-T3b's pause detector below.
            rt_changed, rt_gap = time.monotonic(), 0.0
            bound = time.monotonic() + args.wait_for_f + 1800
            while time.monotonic() < bound and bench.poll() is None:
                if args.plan == "b" and not pressed and n >= 15:
                    page.evaluate("() => document.activeElement && document.activeElement.blur()")
                    page.keyboard.press("f")
                    pressed = True
                    mark("F pressed by the harness")
                st = shot()
                if st["watchdog"] != start_watchdog or (st["rt"], st["rt_pid"], st["rt_restarts"]) != start_rt:
                    window["ended_by"] = f"left the window at frame {st['n']}: watchdog {st['watchdog']!r}, " \
                                         f"real-time card {st['rt']} {st['rt_pid']} {st['rt_restarts']}"
                    marks[-1]["dropped"] = True
                    break
                states.append(st)
                if st["rt_line"] != states[-2]["rt_line"]:
                    rt_gap = max(rt_gap, time.monotonic() - rt_changed)
                    rt_changed = time.monotonic()
                if st["answer"] and st["answer_kind"] != "wait" and window["press"] is None:
                    window["press"] = {"frame": st["n"], "line": st["answer"], "kind": st["answer_kind"]}
                    mark("request line shown", frame=st["n"])
                if st["restart"] and restart_seen is None:
                    restart_seen = time.monotonic()
                    window["restart_frame"] = st["n"]
                    mark("restart line shown", frame=st["n"])
                if restart_seen is not None and time.monotonic() - restart_seen >= args.hold:
                    window["ended_by"] = "hold done"
                    break
            mark("recording ends", reason=window["ended_by"])
            # LN-T3b once the bench has resumed what its later steps stop: the watchdog DOWN then
            # UP, then the real-time line still and moving again (its heartbeat check).
            # A pause is the line still for four times its longest normal gap, at least 1 s (the
            # bench's real-time pause is short). If none is seen within 60 s of the watchdog's
            # return, the bench is past those steps and waits for the fixed build's horizon with
            # every process running, so LN-T3b is recorded then.
            pause = max(4 * rt_gap, 1.0)
            seen_down = seen_up = paused = resumed = False
            up_at = None
            last_d, last_change = None, time.monotonic()
            quiet_end = time.monotonic() + 600
            while time.monotonic() < quiet_end and bench.poll() is None and not resumed:
                st = page.evaluate(PAGE_STATE)
                seen_down = seen_down or st["watchdog"] == "Watchdog DOWN"
                if not seen_up and seen_down and st["watchdog"] == "Watchdog UP":
                    seen_up, up_at = True, time.monotonic()
                if st["rt_line"] != last_d:
                    resumed = seen_up and paused
                    last_d, last_change = st["rt_line"], time.monotonic()
                elif seen_up and time.monotonic() - last_change > pause:
                    paused = True
                if up_at is not None and time.monotonic() - up_at > 60:
                    break
                time.sleep(0.1)
            mark("LN-T3b quiet moment", watchdog_down_up=seen_up, rt_paused_and_resumed=resumed)
            browser.close()
        if bench.poll() is not None:
            print("ln-t6: the bench ended before LN-T3b; its processes are gone, so it is not recorded")
            return 1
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
        bench_rc = bench.wait(timeout=args.wait_for_f + 3600)
    finally:
        if bench is not None and bench.poll() is None:
            # SIGINT, not SIGTERM: bench.py's run_bench stops SLM on the guest in its finally.
            bench.send_signal(signal.SIGINT)
            try:
                bench.wait(timeout=300)
            except subprocess.TimeoutExpired:
                bench.terminate()
                bench.wait()
        web.terminate()
        web.wait()
    mark("bench ended", rc=bench_rc)
    text = bench_log.read_text(errors="replace")
    bench_ev = next((ln.split()[1] for ln in text.splitlines() if ln.startswith("evidence: ")), None)

    (out / "marks.json").write_text(json.dumps(marks, indent=1) + "\n")
    (out / "states.jsonl").write_text("".join(json.dumps(st) + "\n" for st in states))
    raw = (out / "ln-t3.script").read_bytes()
    (evidence / "ln-t3.txt").write_text(SR.text(SR.parse(raw)))
    (evidence / "ln-t3-terminal.json").write_text(json.dumps({
        "recording": "macOS script -r, kept with the private captures",
        "recording_sha256": hashlib.sha256(raw).hexdigest(), "argv": T3_ARGV, "exit_status": t3_rc,
        "label": T3_LABEL,
    }, indent=1) + "\n")
    t3_enc = SR.render(out / "ln-t3.script", out / "ln-t3-terminal", T3_LINE, T3_LABEL, hold=4.0)
    frames = [m for m in marks if m["name"] == "frame" and not m.get("dropped")]
    lines = []
    for i, fr in enumerate(frames):
        dur = (frames[i + 1]["t"] - fr["t"]) if i + 1 < len(frames) else 0.1
        lines += [f"file 'frames/{fr['n']:05d}.png'", f"duration {dur:.3f}"]
    lines.append(f"file 'frames/{frames[-1]['n']:05d}.png'")
    (out / "concat.txt").write_text("\n".join(lines) + "\n")
    enc = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
                          "-i", "concat.txt", "-c:v", "ffv1", "-level", "3", "-pix_fmt", "bgr0",
                          "-fps_mode", "vfr", "take.mkv"], cwd=out)
    (evidence / "take.json").write_text(json.dumps({
        "take": "ln-t6", "take_id": take_id, "commit": code_sha,
        "tree": "clean" if not dirty.strip() else "uncommitted changes: " + " ".join(
            ln[3:] for ln in dirty.splitlines()),
        "bench": {"argv": ["python3", "-I", "tests/guest/bench.py", *bench_args],
                  "exit_status": bench_rc, "evidence": bench_ev},
        "pressed_by": "pressed by the harness" if args.plan == "b" else "plan A: a person at the keyboard",
        "page": {"url": f"http://127.0.0.1:{WEB_PORT}/panel.html?source=replay, then Setup: {bridge}",
                 "browser": "Chromium, headed", "viewport": [args.view_w, args.view_h], "scale": args.scale,
                 "rules": PAGE_RULE_NOTES,
                 "view": None if window["scroll"] is None else (
                     f"Scrolled once before the first frame so {window['scroll']['to']} sits "
                     f"{window['scroll']['margin']} CSS px below the top of the window (scrollY "
                     f"{window['scroll']['scroll_y']}). The view moves; nothing on the page changes.")},
        "window": {"frames": len(frames), "ended_by": window["ended_by"], "request_line": window["press"],
                   "restart_line_frame": window["restart_frame"],
                   "first": states[0] if states else None, "last": states[-1] if states else None},
        "ln_t3": {"exit_status": t3_rc, "render_rc": t3_enc},
        "encode_rc": enc.returncode,
    }, indent=1) + "\n")
    print(f"take: {out} ({len(frames)} frames, ffmpeg rc {enc.returncode})")
    print(f"evidence: {evidence.relative_to(ROOT)}; bench rc {bench_rc}, bench evidence {bench_ev}")
    print(f"window ended by: {window['ended_by']}; LN-T3 exit {t3_rc}, render rc {t3_enc}")
    # After the restart line the window ends at the hold, or earlier when the bench's own next
    # step (the watchdog stopped) reaches the picture: both are the end the take asks for.
    ended_well = window["ended_by"] == "hold done" or (
        window["restart_frame"] is not None and (window["ended_by"] or "").startswith("left the window"))
    ok = (enc.returncode == 0 and t3_rc == 0 and t3_enc == 0 and bench_rc == 0 and ended_well
          and window["press"] is not None and window["press"]["kind"] == "requested")
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dist", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--hold", type=float, default=5.0)
    ap.add_argument("--take", choices=["ln-t6"], default="ln-t6")
    ap.add_argument("--plan", choices=["a", "b"], required=True, help="a for a person to press F, b for the script")
    ap.add_argument("--wait-for-f", type=float, default=900.0, help="ln-t6: the bench's wait for F")
    ap.add_argument("--bench-evidence-dir", type=Path, metavar="DIR",
                    help="ln-t6: passed to the bench as --evidence-dir (a new folder directly under evidence/)")
    ap.add_argument("--viewport", default=f"1280x{VIEW_H}", metavar="WxH",
                    help="ln-t6: the window in CSS pixels (default %(default)s)")
    ap.add_argument("--scale", type=float, default=2.0, help="ln-t6: device scale factor (default 2)")
    ap.add_argument("--scroll-to", metavar="SELECTOR",
                    help="ln-t6: scroll once, before the first frame, so this element's top is near the window's top")
    ap.add_argument("--scroll-margin", type=int, default=12, metavar="PX",
                    help="ln-t6: CSS pixels left above that element (default 12)")
    args = ap.parse_args(argv)
    try:
        args.view_w, args.view_h = (int(v) for v in args.viewport.lower().split("x"))
    except ValueError:
        ap.error("--viewport must be WxH, for example 2000x1125")
    if min(args.view_w, args.view_h) < 320 or not 1 <= args.scale <= 4:
        ap.error("--viewport needs both sides at least 320 and --scale must be from 1 to 4")
    return ln_t6(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
