# Lane LN-Q2: wrappers and a real program

> Update 2026-12-12 (LN-P5W): README and JUDGES now give the new register numbers (33 COVERED of 49 rows), so the hand-off under "Shared files touched" is done. The note below is kept as written.

Branch `lane/ln-wrap`. Guest `ln-b` (QNX 8.0 x86_64 quickstart image, QEMU under TCG, 2 GB). Written for the docs lane to fold into the shared files; nothing here edits README, JUDGES or QNX-MAP.

## What is new

| Item | Where (file: function) | Evidence |
|---|---|---|
| Timed waits on virtual time | `libwarp/warp_wait.c`: `sem_timedwait`, `sem_clockwait`, `sem_timedwait_np`, `sem_timedwait_monotonic`, `mq_timedreceive`, `mq_clockreceive`, `mq_timedreceive_monotonic`, `mq_timedsend`, `mq_clocksend`, `mq_timedsend_monotonic`, `poll`, `ppoll`, `select`, `pselect`, `pthread_cond_timedwait`, `pthread_cond_clockwait`; shared core `timed()`, `timed_masked()`, `cond_until()` | `evidence/coverage-2/<wrapper>-{green,red}.txt`, `evidence/coverage-2/static/<wrapper>.txt`, `docs/coverage.json` |
| `TimerTimeout`, `TimerTimeout_r` | `libwarp/warp_tt.c`: `tt_core()` | same folder |
| `delay()` | `libwarp/warp_sleep.c`: `delay()` | same folder |
| `usleep` COVERED by the register's rule | `libwarp/Makefile` chain mutants, `libwarp/chains.mk`, `docs/coverage-chains.json`, `tools/libc_chains.py` | `evidence/coverage-2/usleep-red.txt` (the mutant leaves out `usleep`, `nanosleep` and `TimerTimeout`) |
| Coverage register, format 2 | `tests/guest/coverage.py`, `tools/verify_evidence.py`: `verify_coverage()`, `coverage_row_problem()`, `coverage_static()` | `python3 -B -I tools/verify_evidence.py --coverage docs/coverage.json` |
| surface_check logs and host test | `tests/guest/surface_evidence.py`, `tests/host/test_surface_check.py` | `evidence/surface-check/` |
| A real program with a documented long-uptime bug | `realprog/coremqtt/` (upstream coreMQTT v2.2.0 and v2.3.0, unmodified, `pins.json`), `realprog/coremqtt/glue/mqtt_uptime.c` (ours), `realprog/run_real.py`, `realprog/guest/run_real.sh`, `tools/verify_realprog.py` | `evidence/real-program/coremqtt/` |

## Coverage

Register: `docs/coverage.json`, format `longnight-coverage/2`, code `4cda82c`. 33 rows COVERED, 16 UNCOVERED (was 13 and 13). Check: `python3 -B -I tools/verify_evidence.py --coverage docs/coverage.json` (exit 0). Every COVERED row has an exact on-target green run (`evidence/coverage-2/<wrapper>-green.txt`), a red run with its mutant (`<wrapper>-red.txt`) and a static hit (`static/<wrapper>.txt`). The first register's files in `evidence/coverage/` are kept as they were.

New COVERED rows (20): `delay`, `TimerTimeout`, `TimerTimeout_r`, `sem_timedwait`, `sem_clockwait`, `sem_timedwait_np`, `sem_timedwait_monotonic`, `mq_timedreceive`, `mq_clockreceive`, `mq_timedreceive_monotonic`, `mq_timedsend`, `mq_clocksend`, `mq_timedsend_monotonic`, `poll`, `ppoll`, `select`, `pselect`, `pthread_cond_timedwait`, `pthread_cond_clockwait`, and `usleep` (was UNCOVERED). The 13 rows COVERED before were re-run at the same commit and are COVERED again.

How a mutant is built changed, by a dated amendment committed before these runs (`docs/PREREG.md`, "2026-12-11: how a coverage mutant is built"): a row's mutant leaves out the wrapper and every libwarp wrapper that the guest libc's own version of the call reaches through its PLT (`docs/coverage-chains.json`, from `tools/libc_chains.py` over `objdump -d` of the guest `/usr/lib/libc.so.6`, SHA-256 `45462065...`; the harness checks the guest libc hash before it runs). Why: QNX libc's `usleep` calls `nanosleep`, which reaches `TimerTimeout`, so a mutant without only `usleep` still ran on virtual time and could never fail. What a chain red run shows, said plainly in each such row's note: the test fails on libc's real-time path. It does not show that the row's own wrapper alone is needed.

What each new test checks (`tests/guest/wraptest.c`):
- Timed waits: an object already ready (posted semaphore, queued message, queue with room, readable pipe) returns at once with the clock unchanged; a wait that cannot be satisfied times out exactly at its virtual deadline. `ppoll`/`pselect` also: with the thread's own mask blocking SIGUSR2, a virtual timer's SIGUSR2 ends the wait with EINTR at +1 s when the caller's mask admits it, and when the caller's mask blocks it the wait runs to its deadline with the signal still pending, handled once unblocked. Condvar waits also: a virtual timer's signal at +1 s ends the wait with 0 (as libc does), a handler sees the mutex free during the wait, the next wait times out at the deadline holding the mutex, and a condvar initialized with `CLOCK_MONOTONIC` waits on that clock.
- `TimerTimeout`/`TimerTimeout_r`: the sleep form (relative and absolute) ends at the exact virtual deadline with 0 time left; a timeout armed and not used does not cut a sleep short; an immediate timeout and an absolute `CLOCK_REALTIME` deadline already past on the virtual clock (warpd `--epoch` 2100, far ahead of the real clock) make `MsgReceive` time out at once with the clock unchanged.
- A test that cannot set itself up exits 2, which the checker never accepts as a red run.

Dev check, not committed evidence: a libwarp built without the one immediate kernel sleep-form call in `tt_core()` failed the `TimerTimeout` and `TimerTimeout_r` tests with "WARP LOST: park on /dev/warp failed: Connection timed out" (exit 86), which is why that call is there.

Design and limits (`libwarp/warp_wait.c` header, `docs/PREREG.md`):
- A timed wait tries the call without blocking; if it would block, the thread parks on warpd until the virtual deadline and tries once more. Exact for single-thread members, the counted shape. Something another process makes ready during the wait is seen at the deadline, not at once.
- `ppoll`/`pselect` with a mask: a signal sent from outside the group in the instant between libwarp's pending-signal check and its mask change is handled before the park, and the wait then runs to its deadline. warpd's own virtual-timer signals arrive only while the thread is parked.
- Condvar waits do not watch the condvar: a signal from another thread or process during the wait is seen at the deadline.
- `TimerTimeout` keeps only the sleep form and immediate or already-passed timeouts on virtual time. A timeout still in the future on another kernel call goes to the kernel as the virtual time left; that wait runs on real time and is an UNCOVERED row.
- A program that arms `TimerTimeout` and then makes a call libwarp turns into a park (for example `nanosleep`) has the armed timeout land on the park, which ends with WARP LOST (exit 86). Fail-closed, not silent.

Still UNCOVERED (16 rows, each with its reason in the register): `TimerTimeout` future timeouts on another kernel call; `pthread_mutex_timedlock` and its forms, `mtx_timedlock`; the timed and clocked rwlock locks; the `pthread_timedjoin` forms; `sigtimedwait`; `cnd_timedwait`, `__pthread_cond_timedwait`, `pthread_sleepon_timedwait`, `intr_timed_wait`; `ClockCycles`; the three `clock_gettime_*_ns` extras; `alarm`; `setitimer`; `TimerCreate`; `TimerSettime`; system page reads; static binaries.

Observation for LN-Q1 (not a claim, not fixed here): in a dev red run of `poll` (2 s real kernel timeout), warpd's footer said `outcome=NONE` with no `uncovered` event; the test still failed on its clock check. The idle scan did not see that wait.

## surface_check

`tests/guest/surface_evidence.py` rebuilds ventd from the counted commit `3b3932f` (its SHA-256 `ea204094...` matches all 15 receipts in `evidence/counted-3/runs.json`), builds the planted fixtures at HEAD, runs `tools/surface_check.py`, and keeps one transcript each in `evidence/surface-check/`: `ventd-counted.txt` PASS (exit 0), `ventd-head.txt` PASS, `planted-clockcycles.txt` FAIL (inline `rdtsc`), `planted-nanosleep.txt` FAIL (`nanosleep`), `planted-thread.txt` FAIL (`pthread_create`, `pthread_join`), `planted-all-expect-fail.txt` (exit 0 with `--expect-fail`). Host test: `tests/host/test_surface_check.py` (synthetic ELF cases for each violation kind, exit codes, and the committed transcripts).

## The real program

Program: coreMQTT (https://github.com/FreeRTOS/coreMQTT, MIT), the MQTT client library from the FreeRTOS project. Upstream source, unmodified, at two pinned releases: `v2.2.0` (commit `59c8c4c`) and `v2.3.0` (commit `3f4cedc`), in `realprog/coremqtt/upstream-v2.2.0/` and `upstream-v2.3.0/`, each file pinned by its git blob id and SHA-256 in `realprog/coremqtt/pins.json` (host test `tests/host/test_realprog.py` recomputes them). The LICENSE files are copied unmodified.

The documented bug, verified on the primary sources (read 2026-12-11): issue #286, "sendBuffer may fail because of tick timer rollover" (closed); fixed by pull request #288, merged 2024-06-04 as commit `e40e9a3` ("Fix time comparison overflow"), first in `v2.3.0`, not in `v2.2.0` (`git merge-base --is-ancestor`). In `v2.2.0`, `sendBuffer()` sets `timeoutMs = getTime() + MQTT_SEND_TIMEOUT_MS` (20,000 ms) and gives up when `getTime() >= timeoutMs`; a send that starts in the last 20,000 ms before the 32-bit millisecond count wraps gives up after its first partial write.

The plan's first candidate, lwIP's timers, did not hold up and was not used: no lwIP release has a documented failure at the 2^32 ms or 2^31 ms wrap of `sys_now()`. The lwip-users thread "Timeout wraparound bug" (Feb 2017) ended with the reporter finding his own `sys_now()` wrapped at the wrong value; savannah bug #52748 is about timeout insertion accuracy, fixed for 2.1.0; bug #29769 was on CVS head and never in a release.

Our code (labelled in its first line): `realprog/coremqtt/glue/mqtt_uptime.c` only. It gives coreMQTT a `getTime()` of 32-bit milliseconds since the program started (from `CLOCK_MONOTONIC`), an in-process broker (CONNECT to CONNACK, PINGREQ to PINGRESP, counting whole PINGREQs), a transport whose `send()` takes one byte per call (our choice: the bug needs a partial write, which a TCP socket gives when its send buffer is full; state this wherever the result is shown), and the client loop: connect with a 10 s keep-alive, `MQTT_ProcessLoop()` once per second of uptime. Its only time calls are `clock_gettime` and `clock_nanosleep`: `tools/surface_check.py` passes on both binaries (`evidence/real-program/coremqtt/surface-check.txt`).

Pre-registered before the runs (`docs/PREREG.md`, "2026-12-11: the real-program runs", commit `00973e8`; plan `realprog/runs.json`): 5 runs per release, `--days 100`, launched like counted runs (`warpd --admit-only`, `warp-run --one-thread --events`, binaries re-hashed before each launch). `v2.2.0`: a `fail` event (MQTT_ProcessLoop failed, MQTTSendFailed) at a virtual day in [49.710038, 49.710270] with `getTime()` in [4,294,947,296, 4,294,967,295], exit 3. `v2.3.0`: no `fail`, a `horizon` event at day 100 (past two wraps), exit 0. Same normalized hash 5 of 5 in each. Predicted from the code before any run: the first PINGREQ in the span is at 4,294,950,000 ms (day 49.710069).

Results (`evidence/real-program/coremqtt/`, code `4cda82c`, receipts `runs.json`, one `.jsonl` log and one `.launch.txt` transcript per run):
- `v2.2.0`: 5 of 5 runs FAIL_DETECTED at virtual day 49.710069 (failure at 4,294,950,000,000,000 ns of virtual time; `getTime()` 4,294,950,000 ms; status MQTTSendFailed; 429,494 whole PINGREQs before it), program exit 3, warpd exit 0, one normalized hash `39dbf74b8858fac2...` in all 5. This is the day predicted from the code before the runs.
- `v2.3.0`: 5 of 5 runs NO_FAILURE to the `horizon` event at day 100 (864,000 whole PINGREQs, past both 32-bit wraps at days 49.71 and 99.42), program exit 0, warpd exit 0, one normalized hash `fb1045e5916c8502...` in all 5.
- Red and green: the red is the unmodified upstream `v2.2.0` failing on its documented day; the green is the unmodified upstream `v2.3.0`, the release with the upstream fix, running past it. The only difference between the two programs is the upstream source.
- `python3 -B -I tools/verify_realprog.py`: exit 0 (both cases PASS, surface_check PASS, prereg PASS).
- Plain-words line for judges: "We ran a real open-source MQTT client library, unmodified, under Long Night. Its documented bug (coreMQTT issue #286) broke keep-alive at day 49.71 of uptime, every time, in minutes; the upstream fix ran 100 days. Our glue gives it a clock, a loopback broker and a link that takes one byte per write, which the bug needs."

Check: `python3 -B -I tools/verify_realprog.py` (reads the receipts, the launch transcripts, the surface-check file and git order: each log's `prereg_sha` must hold the section and the same run plan, and come before the commit that added the log). Beyond the PREREG text it also requires each attempt on record once, exits read from the launch transcript rather than the receipt, an uptime event every day with at least 8,000 pings, the `fail` reason, and the horizon at exactly day 100.

## After merging main (dev checks, not committed evidence)

The committed evidence is at `4cda82c` (coverage) and `4cda82c` (coreMQTT runs), before `origin/main` (LN-Q1's warpd changes, LN-Q3's image work) was merged into this branch at `d524832`. At `d524832`, built in full: the coverage harness re-ran all 33 rows as a partial run (files in `.private/coverage-partial/`, not committed): 33 green PASS, 33 red FAIL as expected, 33 static hits. A dev run of `mqtt-uptime-v2.2.0 --days 50` under the merged warpd failed the same way: `getTime()` 4,294,950,000 ms, MQTTSendFailed, 4,294,950 releases. If the docs lane wants the register and the coreMQTT runs at the merged head, they can be re-run into new folders; nothing here says they were.

## Reviews

Three rounds of Codex (GPT-6.2 Sol) adversarial review, read-only, each on the diff at that point. Every medium-or-higher finding was fixed before the committed runs, or kept as a stated limit above: round 1 (masked-wait signal race, condvar mutex order and cancellation, malformed timeouts, the `TimerTimeout` sleep-form kernel call, overflow, setup failures counting as red, the verifier ignoring chains, a non-discriminating immediate-timeout test, partial runs overwriting evidence); round 2 (format downgrade bypass, pending cancellation, mask tests with no signal, an unsafe handler probe, the armed-timeout test); round 3 (duplicate receipts, receipt-trusted exits, prereg binding by heading only, missing attempts, a loose horizon check, the fail reason, the blocked-signal test). Round 3 was the last allowed.

## Shared files touched (for the docs lane and the merge)

- `docs/PREREG.md`: three dated sections appended (coverage mutants and rows; changes after review; the real-program runs). `origin/main` was merged into this branch (`d524832`): its two new sections come first, then this lane's three, each section whole.
- `tools/verify_evidence.py --prereg` (`verify_prereg()`): it required each parent's PREREG to be an exact prefix at every commit, which no merge of two branches that each appended a section can meet. It now also accepts a merge whose file is the merge base's file followed by each parent's appended text, whole and unchanged, in either order; an edited, dropped or interleaved line is still refused (host tests `test_a_merge_may_keep_both_parallel_sections_whole`, `test_a_merge_that_edits_or_interleaves_parallel_sections_is_refused`). Without this, the merge commit fails that check. Any later lane that appends a PREREG section needs the same rule.
- `tools/verify_evidence.py`: coverage checks (format 2 required, chain lines). `engine/build.py`: builds `realprog/coremqtt` too.
- `docs/coverage.json` is regenerated (49 rows). `README.md` and `JUDGES.md` still say "13 of the 26 entries ... are UNCOVERED, for example `TimerTimeout`"; the new numbers are 33 COVERED and 16 UNCOVERED of 49, and `TimerTimeout` is COVERED for its sleep form and immediate timeouts.

## What is still not done, and why

- Timed waits are exact only for single-thread members (CHOSEN: the park design, which keeps runs deterministic); they do not see another process's change before the deadline.
- `TimerTimeout` with a future deadline on another kernel call stays UNCOVERED (FORCED: making it virtual needs the next kernel call itself, which a wrapper of `TimerTimeout` never sees).
- The unwrapped timed calls listed above stay UNCOVERED (CHOSEN: not in the brief; each arms a future kernel timeout that warpd may find by sampling).
- The guest `ln-b` was started with 4 vCPUs before the orchestrator's 2-vCPU request; it was reniced to +10 and not restarted, because every launch here pins warpd to CPU 3 (`--runmask 8`), which a 2-vCPU guest does not have. `qemu-run/ln-b/run.sh` now says `-smp 2`; a restart would need a different runmask in `cover1.sh` and `run_real.sh`.
