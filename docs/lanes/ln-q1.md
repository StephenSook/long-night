# Lane LN-Q1: engine soundness and multi-process counted runs

Branch `lane/ln-engine-mp`, PR #19. Prototype, not for real-world use. Every number here is a count or a state of our own software. No timing of QNX components is published (QNX licence 4.6(i)). The pass rules use virtual time only. The Mac was under heavy load during these runs; load can make a run slower, but it does not enter any rule.

## In short

1. **The 2 of 5 VOID development runs are explained and fixed.** They were members exiting, not waits that escaped libwarp.
2. **`warpd --hold` makes each scan one snapshot of the whole group.** warpd stops every member process before it reads any thread, and resumes them after. With it, a thread blocked on another member counts as quiet, with several processes and several threads.
3. **Counted runs with several processes and threads**, under a dated PREREG section committed before any of them: 25 runs, 5 cases, every case 5 of 5 under its preregistered rule (`evidence/counted-mp/`).
4. **Two planted failures that were missing now exist**, each red next to green: `--no-quiescence-check` gives an ORDER VIOLATION, and a real-clock tie-break changes the event hash.
5. **`tools/verify_evidence.py --counted-mp`** checks the new counted sets. `--counted` still passes for `evidence/counted-3/`.

## 1. Why 2 of 5 development runs went VOID

The two VOID runs (`evidence/planted/planted-pingpong-20261211T032850Z.jsonl`, `...T033011Z.jsonl`) each logged one `uncovered` wait right as a member finished: member 2 (`b`) in REPLY at virtual 0 s, just after its last round, and member 0 (the parker) in SEND at 10 s, just after its last log line.

What happens: when a QNX 8.0 process exits, the kernel closes its connections from that process's own thread. Each close is a `MsgSendv` with a SEND and REPLY kernel timeout armed. warpd read the thread state, saw a kernel timeout, and logged an escaped wait.

Evidence:
- Red, `evidence/planted-q1/planted-exit-members-20261211T183542Z.jsonl`: 600 short-lived members join and exit while `ventd` parks every virtual second. The warpd before the fix (`88eb10d`, with a stderr diagnostic added: `evidence/planted-q1/warpd-88eb10d-diag.patch`) logged 7 `uncovered` waits, all for short-lived members, and the run is VOID. Its stderr lines (`...183542Z.uncovered.txt`) show for each: state REPLY, kernel call 11 (`MsgSendv`), timeout flags `0x1000050` (armed, SEND, REPLY), and process flags `0x49000004`, which carry `_NTO_PF_TERMING` (the kernel is tearing the process down). The servers named are `procnto` (pid 1) and pid 81927, which `pidin` names `devc-ser8250` (the serial console driver) on this guest. An earlier development run (output not kept) also showed the same closes in SEND on warpd itself, as in the original VOID run at 10 s.
- Checked privately: the guest's `libc.so.6` exit path makes no close and no `TimerTimeout` call (`exit` goes to `_cleanup` and `_exit`, and `__exit` loops on `ThreadDestroy`), so the timed closes come from the kernel's teardown, not from the program.
- Green, `evidence/planted-q1/planted-exit-members-20261211T185645Z.jsonl`: the same 600 members with the fixed warpd: no `uncovered` wait in the log or on stderr, and the run is not VOID.
- Green on the original fixture, without `--hold`: `planted_pingpong` 5 of 5 runs NO_FAILURE in the right order (`evidence/planted-q1/planted-pingpong-2026121119*.jsonl`, label "no hold").

The fix:
- `engine/warpd/main.cpp:member_exiting` reads the member's process flags before any of its threads. A member marked terminating (or a zombie, or one procfs refuses) is not quiet, and its threads are not read. warpd waits for its close.
- `libwarp/warp_core.c:warp_bye` (an `atexit` handler) sends `DCMD_WARP_BYE` at exit, before the kernel starts the teardown. `engine/warpd/main.cpp:on_bye` marks the member as leaving: not quiet, and never stopped again. Its log lines still count until its connections close.

## 2. Closing the race: `--hold`

The ping-pong race: the scan reads one thread at a time, and while warpd waits for each read, members run. One member can wake another after the scan read it as blocked, then block itself before the scan reads it.

With `--hold` (`engine/warpd/main.cpp:group_quiet`, `hold_member`, `resume_member`), warpd stops every member process with `DCMD_PROC_STOP` (a debugger stop through `/proc/<pid>/ctl` opened for write) before it reads any thread, and resumes each with `DCMD_PROC_RUN` after. Probe P11 (`probes/p11_hold.c`, `evidence/hold-probe/`) measured, on the guest:
- the stop is synchronous: a busy thread's counter never moved after the stop returned (2000 of 2000 cycles);
- a blocked thread keeps its state while held (REPLY, SEM, CONDVAR, NANOSLEEP), and its kernel timeout flag;
- a held thread woken by `sem_post` no longer reads as SEM (in each of the 1114 cycles where it was posted while held), and does not run until resumed;
- no unblock request reaches the server a held thread waits on; no blocked call returned early (0 EINTR and 0 spurious wakes, counted by the subject in the runs where it finished: `p11-20261211T183430Z.txt`, `p11-exit-release-...`);
- only one handle may be open for write at a time (a second gets EBUSY);
- with `_DEBUG_FLAG_RLC` set, closing the write handle lets a stopped process run again, also while a read-only handle stays open.

So while every member is held, a thread can only go from quiet to not quiet, never back. If every thread reads as quiet after the last member is held, the whole group was quiet together at the moment the last member stopped. In that snapshot warpd counts as quiet a thread blocked on a semaphore, condition variable, mutex, message queue, or on a QNX message to another member (`thread_quiet`, commit `b39fdac`). A message to warpd itself, or to a server outside the group, is not quiet. Threads are allowed: the second-thread VOID rule applies only without `--hold`.

A danger found on the way: the write handle makes warpd the member's debugger, and the kernel stops a debugged process at termination until that handle closes. One development run left a member stopped in its exit for good (`evidence/hold-probe/stuck-at-exit-20261211T183515Z.txt`: STOPPED, debug reason `_DEBUG_WHY_TERMINATED`, in `ThreadDestroy`). warpd now lets go of a member before it exits (`release_debugger`): on `DCMD_WARP_BYE`, and at the next scan that finds a member exiting without saying goodbye. It never stops a member that is leaving or that the kernel marks as exiting, and it keeps scanning an idle group under `--hold` so a dying member is let go. P11 shows both sides at exit: a stop made while procfs can still read the process is released when the write handle closes (`p11-exit-release-20261211T185622Z.txt`), and a stop made after procfs refuses the process (EINVAL) was not released when the handle closed; that process is still stuck (`p11-exit-freeze-20261211T185612Z.txt`). The 2000-cycle numbers above come from that run's first part, which completed.

Other parts of the same change:
- `--admit-only` may be given once per process (`Admit`, `admitted_alive`, `group_formed`); virtual time does not move until every admitted process has joined or died, and warpd ends only once each has joined or died.
- `--closed-group` (needs `--hold`): a group that is quiet with nothing due can never move again; warpd logs a VOID with the reason `stall: every member thread is blocked and nothing is due` and every thread's state, ends the members and exits (`stall`).
- A member that cannot be resumed gets its parks answered with an error and is dropped, and the run is VOID (`group_quiet`, commit `67c5a26`).

## 3. Counted runs with several processes and threads

PREREG section "2026-12-11: counted runs with several processes and threads (stated before they run)", commit `f47d935`, with the plan `scenarios/runs/mp-counted.json` (committed in `e782ebc`). The fixture is `tests/guest/mp_group.c`, launched by `engine/guest/run_mp.sh` with warpd `--runmask 8 --hold --closed-group --admit-only <pid> [--admit-only <pid>] --exit-when-empty`, run by `engine/run_mp_counted.py`, receipts in `evidence/counted-mp/runs.json`.

All 25 runs were made at code `370457d` (warpd SHA-256 `0b94643f...`), each with a fresh pair of processes, and committed in `c492a6a`:

| Case | Group | Preregistered rule | Result |
|---|---|---|---|
| mp-ties | two processes, 20 rounds; each round both park on the same virtual instant, and which one reaches warpd first changes from run to run | NO_FAILURE, member events exactly `mp_expected('ties', 20)`, one hash | 5 of 5, one hash `e7ace8a7...` |
| mp-threads | one process with two threads, same program | same rule with `mp_expected('threads', 20)` | 5 of 5, one hash `d8014e48...` |
| mp-msg | two processes, 10 rounds of QNX `MsgSend`/`MsgReceive`/`MsgReply`; the client waits for each reply while the server sleeps half a virtual second | same rule with `mp_expected('msg', 10)` | 5 of 5, one hash `ea908ca7...` |
| mp-refuse | two processes; one makes one 3-second real timed wait (`sigtimedwait`) | VOID with exactly one `uncovered` event for member 1, thread 0, SIGWAITINFO | 5 of 5 VOID as required |
| mp-stall | two processes that each wait for the other after 1 and 2 virtual seconds | VOID at virtual second 2 with the stall reason, both threads blocked in SEM | 5 of 5 VOID as required |

The member exit statuses were as registered: 0 for both processes in mp-ties, mp-msg and mp-refuse and for the one process in mp-threads; 137 for both in mp-stall (ended by warpd). warpd exited 0 in all 25.

Check: `python3 tools/verify_evidence.py --counted-mp evidence/counted-mp/runs.json` (needs a full git clone: it checks that the PREREG section's commit comes before each run's code and before the commit that adds its log).

## 4. Planted failures

- **ORDER VIOLATION** (`engine/warpd/main.cpp:order_violation`). With `--no-quiescence-check` warpd releases without waiting, but still reads the group at each release; a release made while a member thread was running is printed as ORDER VIOLATION and voids the run. Fixture `planted_pingpong` under `--hold`: red (`--hold --no-quiescence-check`) 5 of 5 VOID with the ORDER VIOLATION reason, and the parker woke at 10 s before `a` at 11 s; green (`--hold`) 5 of 5 NO_FAILURE with `a` at 1 s, then the parker at 10 s. Logs: `evidence/planted-q1/planted-pingpong-hold-*.jsonl` (labels in `evidence/planted-q1/runs.json`). Run: `python3 -I tests/guest/planted_mp.py pingpong --repeat 5`.
- **Real-clock tie-break** (`--real-clock-ties`, `DueLater`). Fixture `mp_group ties`: each round both processes park on the same virtual instant, and which one reaches warpd first changes from run to run. Green (counted arguments): 10 of 10 runs logged exactly `mp_expected('ties', 20)` with one normalized hash. Red (`--real-clock-ties`, equal deadlines go to the earliest real arrival): 9 runs with 80 events gave 9 different hashes. One more red run (`planted-ties-rt-20261211T190548Z`) logged no events: one member never mapped the shared object; run_mp.sh's output was not kept for that run, so the cause is not found (the harness now keeps it as `<run>.out.txt`). Run: `python3 -I tests/guest/planted_mp.py ties --repeat 5`.

## 5. Verifier

`tools/verify_evidence.py --counted-mp RUNS_JSON` (`verify_counted_mp`, `mp_rule_problem`, `mp_receipt_problem`, `mp_order_problem`, `mp_expected`): the plan is read from the PREREG section's commit; exactly 5 receipts per case, one per run id, each naming `<receipts folder>/<case>/<run_id>.jsonl`; log bytes, header, launch (exact warpd, warp-run and mp_group arguments, the batch folder of this commit, the reader self-test, warpd's mode line), integer exit statuses and runner verdict are bound to the receipt; the committed bytes must equal the bytes checked; the PREREG section must come before each run's code and the code before the log's commit. A multi-process log is never checked by the ventd rules. Host tests: `tests/host/test_mp_counted.py` (20 tests). `python3 -B -I tools/verify_evidence.py --counted --runs evidence/counted-3/runs.json evidence/counted-3/*/*.jsonl` still passes.

## 6. The multi-process claim, exactly

With `warpd --hold`, for a group of admitted processes that no outside process acts on, warpd releases the next virtual deadline only at a moment when every thread of every member is blocked, read from the kernel while every member is stopped. That covers threads blocked on each other (semaphores, condition variables, mutexes, message queues) and QNX messages between members. Equal deadlines are released by member slot, then thread. On the QNX 8.0 guest this gave the expected event log, with one hash per case, in 5 of 5 runs for two processes (mp-ties), one process with two threads (mp-threads) and two processes passing QNX messages (mp-msg); it marked a real timed wait VOID in 5 of 5 (mp-refuse) and reported a deadlock as a stall in 5 of 5 (mp-stall).

Not claimed:
- Groups that a process outside them acts on: an outside post or message can wake a member after the scan; that is not checked.
- Waits libwarp does not wrap are still found by sampling, not prevented (mp-refuse shows one caught).
- A member that dies without saying goodbye (a signal, `_exit()`) at the very moment warpd stops it can be left stopped in its exit (P11, `p11-exit-freeze-...`). Every exit through `exit()` says goodbye first, so it cannot.
- Without slot hints (`WARP_MEMBER`), slots follow the order processes say hello, so tie order is only fixed when each process has its own slot, as `run_mp.sh` gives.
- The counted ventd runs (`evidence/counted-3/`) are unchanged: one process, one thread, no `--hold`.

## 6b. Nothing the existing planted tests cover changed

The existing planted tests, rerun against this lane's warpd in its default mode (no `--hold`): signal, thread, timedreply, shortthread, lost, admit, spawn, selftest (both arms), utf8, deadtimer, uncovered and reserved kinds, 13 runs, all passed their checks (`evidence/planted-q1/regress/`, moved there so `evidence/planted/runs.json` is not edited).

## 7. Reviews

Codex (GPT-6.2 Sol, read-only, pinned diffs), 3 rounds:
- Round 1 (`88eb10d..a760d45`): 4 high, 5 medium. Fixed: a failed resume could leave a stale heap entry (`67c5a26`); a member REPLY-blocked on another member could never be quiet (`b39fdac`); an idle `--hold` group stopped scanning, so a dying member could stay stopped (`948ef07`); warpd could finish before the group formed (`779ab18`); `--closed-group` without `--hold` could never see a deadlock (`76d044f`); unbounded setup waits in mp_group (`51a3eb9`); SUMS rows not checked by name (`45931af`). Not changed: an outside process waking a member between scan and release is the closed-group assumption (section 6); tie order without slot hints (section 6).
- Round 2 (`a760d45..30e6221`): 3 high, 2 medium, 1 low, all fixed: scan while the group forms and watch admitted processes from startup (`1c02fcc`); one receipt per run id, plan from the PREREG commit, commit order of logs (`6f90d3a`); staged binaries and receipts for attempts with no log (`3873b5a`).
- Round 3 (`30e6221..3873b5a`, the last round allowed): 1 high, 2 medium, 1 low, all in the verifier and runner, all fixed (`122bd1a`, `d1c44ce`). No warpd defect was found in round 3.

## 8. Commands

```sh
python3 -I engine/build.py                                  # in the qnx-dev container, all binaries
python3 -I tests/guest/planted_mp.py exitvoid --warpd <old warpd>   # red; without --warpd: green
python3 -I tests/guest/planted_mp.py pingpong --repeat 5
python3 -I tests/guest/planted_mp.py plainpong --repeat 5
python3 -I tests/guest/planted_mp.py ties --repeat 5
out="evidence/mp-recheck-$(date -u +%Y%m%dT%H%M%SZ)"
python3 -I engine/run_mp_counted.py --out "$out"            # needs committed code
python3 -I tools/verify_evidence.py --counted-mp "$out/runs.json" --uncommitted
sh probes/run_p11.sh 2000                                   # on the guest, P11
```

## 9. For the docs lane

- `docs/ASSUMPTIONS.md:135` says "the cause is not found" for the 2 of 5 VOID runs; the cause is in section 1. Its "Counted runs are single-member, single-thread" now holds for the ventd runs only.
- `docs/ASSUMPTIONS.md` P4 to P10 could gain a P11 row (section 2).
- The warpd void reason for a second thread now ends "without --hold the quiescence check covers single-thread members only" instead of "quiescence is proven for single-thread members only" (new logs only; old logs keep the old text).

## 10. Guest state

Guest `ln` holds three processes stuck in their exit from the development runs and probes above (pids 29667355, 41943069, 42881052, all STOPPED). They hold no device and do not affect runs, which use new folders. A reboot of `ln` clears them.
