# Lane FILM-LN: the LN-T6 film take (F pressed in the live panel)

Branch `lane/film-ln`, written on `origin/main` at `ec9ef57`, rebased onto `067699e` (LN-P5W's
panel changes). Prototype, not for real-world use.

LN-T6 is the film's spine take: the live panel, F, the aged copy's planted fault, and SLM's
restart into the fixed build. Before this lane `tests/guest/film_take_ln.py` recorded the
panel only with a bench that presses F itself or not at all, and `tests/guest/fkey_panel.py`
kept stills only. Now `film_take_ln.py --take ln-t6` records it as lossless 2x frames while
`bench.py --wait-for-f` waits for an F from outside the bench.

## What changed

| File | Change |
| --- | --- |
| `tests/guest/film_take_ln.py` | New mode `--take ln-t6 --plan a\|b` (`ln_t6()`). The LN-T1 mode is unchanged. Each recorded page state also lists every "virtual day <number>" in the page's running text (`day_text`), for rule 7. |

How `ln_t6()` works, in order:

1. Starts `python3 -I tests/guest/bench.py --wait-for-f 900` as its own process (its output
   goes to the private take folder).
2. Opens the built panel in a HEADED Chromium owned by the script, from
   `http://127.0.0.1:4193/panel.html?source=replay`, so the page never opens the panel's
   default bridge. Once the bench prints that both copies are ALIVE, the panel's own Setup
   form points it at this guest's bridge (`QNX_GUEST_HTTP_PORT` in `.private/guest.env`).
3. Two page rules, installed before the page's own scripts run and written into
   `take.json`: the guest date block is hidden, and in the F block's request line the
   virtual-day figure is replaced by the words "day hidden" (the line reads "Requested at
   virtual day hidden. The aged copy's next start runs the fixed build."). Nothing else on
   the page changes. The web source is not edited.
4. Waits for LIVE, the F control enabled, both cards ALIVE and "Watchdog UP". Fills the
   token field from `.private/bench/swap-token` (a password field; the token is never
   printed or logged) and moves focus out of it.
5. Records frames from then on. Plan A prints `READY` and waits for a person's F. Plan B
   presses F itself after the first frames (`take.json`: "pressed by the harness").
6. Records through the request line, the fault card, the restart and the "Restarted on the
   fixed build" line, plus `--hold` seconds (default 5). The window ends at once, without
   that frame, if the watchdog or the real-time card changes, because the bench's later
   steps stop the watchdog and pause the real-time copy. In practice the bench's watchdog
   step starts soon after the restart, so the window ends there, before the 5 s hold.
7. LN-T3b (`uname` and `pidin`, as in LN-T1) is recorded once the bench has resumed both:
   the watchdog DOWN then UP, then the real-time line still and moving again (or 60 s after
   the watchdog's return). It is never recorded after the bench has ended.
8. Lets the bench finish and writes its exit code and evidence path into `take.json`. The
   script exits 0 only when F was requested, the restart line was recorded, the window
   ended at the hold or at the bench's next step, LN-T3b and both encodes succeeded, and
   the bench exited 0.

## Run it (Monday, on the merged build)

```sh
python3 -I engine/build.py
python3 -I tools/build_ifs_ln.py --out <guest folder>/ifs-ln.bin   # then cold-boot the guest
(cd web/site && npm ci && npm run build)
<venv>/bin/python -I tests/guest/film_take_ln.py web/site/dist ~/dev/qnx-films/captures/long-night/live --take ln-t6 --plan a
```

The bench refuses to run unless `build-qnx/build-record.json` names the commit checked out
now, so build after the last commit. The venv needs Playwright and Pillow.

Plan A, what the person at the Mac does: wait for `READY` in the terminal, click once on the
dark background of the Chromium window (not in the token field), press F once. Press soon
after READY: the bench stops waiting at the aged copy's fault, so a late press fails the
take. The take notes then add: "F was pressed by hand on the keyboard, by me".

## Dry runs, 2026-12-12 (plan B, harness pressed F)

Guest `ln-c` (its own ports), cold-booted each time on an IFS built at the commit checked out,
with this lane's `film_take_ln.py` change not yet committed (that file is not a bench input,
so the bench's clean-tree check passed). The footage, each bench evidence folder and the
`runs.json` line each bench appended stay private under
`~/dev/qnx-films/captures/long-night/live/`; `runs.json` was restored in the repo each time.
Each take was checked against Step 2 of the capture plan by a script over the recorded page
states and the bench files, and by eye on three frames at full size (start, fault, last) and a
strip of 22 frames across the window (no gap, no jump in either).

- `ln-t6-20261212T153810Z`, on `ec9ef57` (before LN-P5W's panel merge): 245 frames, encode,
  bench and LN-T3b all exit 0. All rules PASS.
- `ln-t6-20261212T155517Z`, on `067699e` rebased (after it): 236 frames, encode, bench and
  LN-T3b all exit 0. All rules PASS except rule 7, see below.

| Rule (capture plan, LN-T6) | `...153810Z` | `...155517Z` | What was seen |
| --- | --- | --- | --- |
| 1. LIVE and "Guest connected." from the first frame | PASS | PASS | frame 0 on |
| 2. Both lines moving, both ALIVE, Restarts 0, same hash prefix | PASS | PASS | `874e24e4a154` on both at frame 0 |
| 3. Request line with "day hidden"; exactly one accepted request | PASS | PASS | frame 16 in both; `fkey.json`: 1 accepted, pressed by "outside the bench" |
| 4. Red card: PLANTED DEFECT, alarm table full, day 170.666667, a 64-hex hash, "(uncalibrated)" | PASS | PASS | frames 213 and 204; the label now reads "Event SHA-256" |
| 5. Aged ALIVE, new PID, Restarts 1, new prefix, "Restarted on the fixed build" line | PASS | PASS | frames 217 and 207, prefix `bef66bcd220d`, was `874e24e4a154` |
| 6. Real-time card same PID, Restarts 0, same frame as 5 | PASS | PASS | frames 217 and 207 |
| 7. No guest date, no second day figure, no frozen left line | PASS | FAIL | the page rules held on every frame and the left line never held still for more than 2 frames, but after the panel merge the page lede reads "... ran to virtual day 3,652." in every frame of the live take |
| 8. Bench exit 0; second aged run exit 0; `NO_FAILURE` in `slog2.txt` | PASS | PASS | `aged.exits`: second ventd-aged exit 0 |
| LN-T3b: `uname` and the pidin rows | PASS | PASS | `QNX qnxqemu 8.0.0 ... x86pc x86_64`; lnwatch 50f, ventd 45f, lnbridge 35f, warpd 30f; the aged copy shows as `ventd-fixed` at 10r after the restart |

Rule 7 on the second take was failed by eye, not by the script: the script then counted only
decimal figures and the request line. The new `day_text` field closes that gap. Red and green
on the built panel: removing the lede removes exactly its one "virtual day 3,652" from
`day_text`, and the private checker fails rule 7 on any `day_text` entry.

Earlier tries the same day, both kept private:

- `ln-t6-20261212T151741Z`: rules 3 and 7 FAILED. The page rules never loaded (the first
  init script wrote to `document.documentElement` before it existed and threw), so the
  request line showed its day figure and the guest date showed. The red card also sat below
  a 1200 px window. Fixed: the rules now install through a MutationObserver that waits for
  the page, the script refuses to record unless the page reports the rules in place, and the
  window is 1800 px tall. Checked red and green in a browser against the old and new script.
- `ln-t6-20261212T152729Z`: all 8 rules PASSED, but the script exited 1, because it waited
  for the 5 s hold while the bench's next step always ends the window first, and its LN-T3b
  wait never saw a pause, so LN-T3b ran after the bench ended (no pidin rows). Fixed as
  described in steps 6 to 8 above.

## Findings for the edit and the plan

- Since LN-P5W's merge the panel lede says "In the default replay, F was pressed first, so
  the aged copy came back on the fixed build and ran to virtual day 3,652." It shows in live
  mode too, so the live take carries a replay sentence and a second virtual-day figure in
  every frame. Two ways out, for the coordinator: show that sentence only when the source is
  the replay (a panel change, LN-P5W's files), or a page rule in the recorder that hides it.
  This lane did neither.
- The forecast row reads "170.666667 to 170.666667": the same value as the fault's day, in
  a second place inside the window. Rule 7's check counts distinct figures, so it passed;
  the editor should decide whether that row is shown or cropped.
- The 5 s hold after the restart line cannot happen with the bench as it is: its watchdog
  step starts right after the restart, and the script ends the window there. The restart
  line, both cards and the red card are all in the last frames, so the beat is complete.
- The LN-T1 mode in this file still calls the bench's old `setup(code_sha)` and `aged_back`,
  which `main` no longer has. It was not touched here. LN-T6 does not use it.
- Each bench run appends a line to the tracked `evidence/fkey-panel/runs.json`. For a dry
  run, restore it. For Monday's final take, keep it until the coordinator decides which of
  that take's files are committed.

## Checks run (bare exit codes)

| Check | Exit |
| --- | --- |
| `python3 tools/check_repo.py` | 0 |
| `python3 tools/check_banned_api.py` | 0 |
| `python3 tools/check_trailers.py` | 0 |
| `python3 -m unittest discover -s tests/host` (331 tests on the rebased branch, 2 skipped) | 0 |
| `python3 tools/numbers.py --check` | 0 |
| `tools/verify_evidence.py` `--prereg`, `--counted`, `--counted-mp`, `--forecast`, `--coverage` (CI's arguments) | 0 each |
| `python3 -B -I tools/verify_realprog.py` | 0 |
| `python3 -B -m py_compile tests/guest/film_take_ln.py` | 0 |
| `day_text` red and green on the built panel (Playwright, replay mode, no guest) | 0 |

The web job was not run: nothing under `web/` changed.
