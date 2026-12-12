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

On ln-c at `dd14b06` (private run, before the fix):

- Poll mode, 300 rounds (600 execs): 253 rounds had wrong answers while the child was alive, 400
  wrong answers in all, every one EINVAL, at most 2 in a row. After reaping: EINVAL 295, ESRCH 5.
- Hello mode, 500 rounds: 1,000 hellos, 0 wrong answers.

So a single wrong answer during polling is normal for a live process, and a hello comes only after
the exec is over, when the handle answers right.
