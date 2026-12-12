# LN-BENCH-VOID

## The failure

A dry run of the film take (`tests/guest/film_take_ln.py --take ln-t6 --plan b`) on a fresh boot of
guest ln-c at `dd14b06` failed: take exit 1, bench exit 1, 15 checks failed. The aged copy's first
run ended VOID at virtual day 0 with 1 event, reason "no admitted process joined". So the aged copy
already showed Restarts 1 when recording started, and the bench's later steps came early.

What the failed bench left (untracked, in the film-ln worktree):

- The first aged log: one `void` event, `{"reason":"no admitted process joined"}`, outcome VOID, 1 event.
- `aged.out` (stderr of the launcher): `WARP LOST: cannot open /dev/warp for events: No such file or directory`.
  That line is `engine/warp-run/warp-run.c:166`: warp-run, not yet the member, found `/dev/warp` gone.
- `aged.exits`: `warpd run 1 exit 0`, then `ventd-aged pid ... exit 86` (WARP_LOST_EXIT).
- The guest's slog2: warpd said it was ready, then "run ended: outcome VOID, 1 events" soon after.
  It never logged "refused a hello": no hello ever came.

## Root cause

warpd closed admission while the admitted process was alive, in the middle of an exec.

1. `config/bench/start-aged.sh:52-58` starts a launcher subshell that waits for `/dev/warp` and then
   execs warp-run, which execs ventd. warpd gets `--admit-only <subshell pid>`.
2. Until that process says hello, warpd asks its procfs handle `DCMD_PROC_INFO` at every idle poll
   (`engine/warpd/main.cpp:1559`, and `try_release` at 823-829, through `group_formed` at 230-235).
   That polling started in `1c02fcc`.
3. `admitted_alive` (`engine/warpd/main.cpp:207-217`) closes admission for good at the first answer that
   is not "EOK, this pid" (line 212-214: `a.closed = true`).
4. While a process execs, that answer fails for a moment: QNX 8.0 returns EINVAL on the same handle,
   and the next answer names the process again (measured below). An exited process also answers
   EINVAL, so one answer cannot tell the two apart.
5. With admission closed and no member, `group_formed()` is true, so warpd voids the run "no admitted
   process joined" and exits (`engine/warpd/main.cpp:1573-1577`), and `/dev/warp` goes away.
6. The launcher, now warp-run, opens `/dev/warp` for events, finds it gone and exits 86
   (`engine/warp-run/warp-run.c:163-167`). SLM restarts the aged copy (`start-aged.sh` maps 86 to
   exit 1), so it shows Restarts 1 before the take starts recording.

A poll lands in an exec window only by chance, so the bench fails only now and then. Counted runs
start the same way (`engine/guest/run1.sh`, `engine/guest/run_mp.sh`), so they were exposed too. None
of them hit it: no log under `evidence/` has the reason "no admitted process joined", and a counted
run needs a clean exit to count.

## Measurement: the procfs handle across an exec

`tests/guest/admit_exec.c` (built by `tests/guest/Makefile`). The probe forks a child, opens
`/proc/<child>/ctl` before the child execs (as warpd does), lets the child exec twice (the launcher's
two execs), and asks `DCMD_PROC_INFO` as fast as it can until the child is reaped, with warpd's own
test (`EOK` and `info.pid == pid`). A wrong answer counts only when a right answer follows it, so the
process was alive. Hello mode asks once at each new image's first code (a constructor, where
libwarp sends its hello).

Two runs on ln-c (the kernel's behaviour, the same on either warpd):

- Before the fix, a private run at `dd14b06`: poll mode, 300 rounds (600 execs), 253 rounds with
  wrong answers while the child was alive, 400 wrong answers, every one EINVAL, at most 2 in a row;
  hello mode, 1,000 hellos, 0 wrong.
- Committed, `evidence/planted-admitexec-20261212T225646Z/admit-exec-probe.txt` (code `1af5003`):
  poll mode, 300 rounds (600 execs), 275 rounds with wrong answers while the child was alive, 530
  wrong answers, every one EINVAL, at most 1 in a row; after the child was reaped, EINVAL 294 and
  ESRCH 6. Hello mode, 300 rounds: 600 hellos, 0 wrong.

So a wrong answer during polling is normal for a live process, an exited process gives the same
answer, and a hello comes only after the exec is over, when the handle answers right.

## The fix

- `engine/warpd/main.cpp` `admit_state` (replaces `admitted_alive`): an answer that is not "EOK, this
  pid" makes the admitted process unsure, not gone. It is gone, and admission closes for good, only
  once the answers have stayed wrong for 2 s and at least 5 polls (counted at most once per half idle
  poll, so several callers in one wake-up do not add up). A right answer ends the run of wrong ones;
  the first time that happens warpd says so once on stderr and in slog2 ("answered wrong and then
  right again (an exec); still admitted"), with no count and no time.
- `group_formed`: an unsure process has not joined and is not gone, so time stays at 0 and the idle
  poll keeps running. Every unjoined process is asked on each pass, so several that die together
  wait at the same time.
- `on_hello`: a hello still needs a right answer at that moment. An unsure handle refuses the hello
  but does not close admission.
- Startup (`main`, `--admit-only`): a pid whose handle is unsure is asked again until it answers
  right or is gone, so a launcher caught in an exec is not "no such process".
- End of `main`: a warpd stopped by a signal before any admitted process joined now writes VOID
  ("warpd stopped before an admitted process joined"). Before, its footer said NO_FAILURE with no
  events (review round 1; the wait for an unsure process made that window longer).
- What it costs: a launcher that really dies before it joins now ends the run 2 s later than before.
  `start-aged.sh` waits up to 10 s for warpd after its member exits, so the bench is unaffected.
- What it does not change: pid reuse. Admission still follows the handle opened at startup, a
  closed admission never reopens, and a hello still needs the handle to name the sender now.

Harness changes:

- `tests/guest/film_take_ln.py`: before the first frame, and again on the first frame's own state,
  the take requires LIVE, both cards ALIVE and Restarts 0 on both; otherwise it records nothing,
  prints why and exits 1 (a legitimate precondition, not a retry). On an early exit it stops the
  bench with SIGINT, which runs the bench's own teardown (`run_bench`'s `finally` calls `stop()`);
  SIGTERM skipped it and left SLM running on the guest. The bench now runs in its own session, so a
  Ctrl+C at the terminal reaches only the take. `--bench-evidence-dir DIR` passes `--evidence-dir`.
- `tests/guest/planted_run.py` `run_planted(pre=...)`: a command the launcher execs before warp-run.
- `tests/guest/planted_p5g.py admitexec`: the red, green, gone and stopped runs below.

## Evidence

Red and green, `python3 -I tests/guest/planted_p5g.py admitexec --repeat 3` at code `1af5003`:
`evidence/planted-admitexec-20261212T225646Z/` (receipt `runs.json`, 9 runs, every check PASS, exit 0).
The launcher execs `admit_exec --chain 3000` before warp-run, so warpd's idle polls meet many exec
windows before the member joins.

- Red, the warpd before the fix (`.private/old/warpd-dd14b06`, sha256 `650c6aec...`, built at
  `dd14b06`), 3 of 3: VOID "no admitted process joined", the member never joined, warp-run printed
  `WARP LOST: cannot open /dev/warp for events` and exited 86. This is the bench failure, on demand.
- Green, this commit's warpd, 3 of 3: warpd printed its "answered wrong and then right again" line
  (copied to `*.recovered.txt`), the member joined and exited 0, NO_FAILURE, no void event.
- Gone: the launcher execs a missing path and exits 127 before it joins: still VOID "no admitted
  process joined".
- Stopped: the launcher is alive and has not joined, and this run's warpd gets SIGTERM: VOID
  "warpd stopped before an admitted process joined", not NO_FAILURE.

The film take and the bench, end to end, guest ln-c:

| | Boot image and bench | Runs | First aged run VOID | Every check passed |
| --- | --- | ---: | ---: | ---: |
| Before | `dd14b06` | 5 plan-B takes, 3 plain benches, plus the failed take that started this lane | 1 of 9 (the failed take) | 8 of 9 |
| After | boot image `ce86880`, bench `f29bb33` (same warpd as `1af5003`) | 5 plan-B takes, 3 plain benches, fresh cold boot | 0 of 8 | 8 of 8 (39 of 39 checks each) |

- Before: `evidence/bench-void-20261212/before-dd14b06.txt` lists each run (their full run folders are
  kept privately, outside the repo). The race is rare end to end: a poll must land inside an exec.
- After: `evidence/bench-void-20261212/` holds the 8 bench run folders and their `runs.json`; the five
  takes' own records (`take.json`, LN-T3) are in `evidence/bench-void-20261212/film/`. Every take exit
  0, bench exit 0, window ended at the hold or at the bench's next step, restart line recorded.
- Load: three of the after runs (the take started 21:34Z, the bench started 22:06Z and the take
  started 22:17Z) overlapped a period of heavy load on the Mac from other work. All three passed.
- None of the 8 after runs printed warpd's recovery line, so their polls never met an exec window;
  they show the fix changes nothing else in the bench and the take. The planted green runs show it
  holding admission when a poll does meet one.

## Review

Codex (gpt-6.3-astra, `codex exec`, read-only, pinned bases):

- Round 1 (`dd14b06..34983e0`): 1 high, 5 medium. Fixed: the stop-before-join footer (high), every
  admit asked each pass, `--repeat 0` refused, the green arm proves recovery, the take checks the
  first frame's own state, the bench in its own session.
- Round 2 (`34983e0..ce86880`): 3 medium, none in warpd. Fixed: the stopped arm signals only its own
  warpd while its launcher is alive. Not fixed: a second Ctrl+C typed while the bench is already in
  its teardown can still interrupt that teardown (`bench.py` `stop()`); plan A needs no Ctrl+C.
- No round 3: round 2 found no product defect.

## Still open

- Counted runs (`engine/guest/run1.sh`, `run_mp.sh`) start the same way and were exposed to the same
  race before the fix. None of them hit it, and no new counted runs were made, so the PREREG is
  unchanged.
- The deployed site's replay data is unaffected: no file under `web/` changed.
