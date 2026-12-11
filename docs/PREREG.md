# Pre-registration: Long Night

Written and committed before any probe or counted run. Changes after the first counted run are new dated sections; the original text stays.

Date: 2026-12-10. Platform: QNX 8.0.5 (805r1 image) in QEMU 11.1.4 under TCG, 4 vCPU, 4 GB, on a MacBook Pro M5 Pro. Every published result is about our own software on that platform. No timing or performance claims about QNX components, and no comparison with any other operating system (QNX licence 4.6(i)).

## The planted defects (in `ventd`, our own test program, labelled planted everywhere)
- `table`: an alarm table that fills one slot per hour and has 4,096 slots, so it fails at hour 4,096 = virtual day 170.667.
- `wrap`: a 32-bit counter of 10 ms ticks, which wraps at 2^31 ticks = virtual day 248.551 when read as signed.
- `none`: the fixed build, expected to run past 3,652 virtual days (10 years).

## Counted runs (5 per case, fresh guest boot not required, fresh process start required)
| Case | Pass rule |
|---|---|
| table | the failure is detected at a virtual day in [170.666, 170.667] in 5 of 5 runs |
| wrap | the failure is detected at a virtual day in [248.551, 248.552] in 5 of 5 runs |
| none | no failure before virtual day 3,652 in 5 of 5 runs |
| determinism | the normalized event log has the same SHA-256 in all 5 runs of a case |

A run that loses `/dev/warp` mid-run is VOID, counted and published as VOID, never as a pass.

## Forecast (stated before it runs)
At virtual day 20 the forecaster fits the alarm-table growth and gives a 95% interval for the failure day (block bootstrap, 10,000 seeded resamples). Pass: the real failure day lands inside the interval for 5 of 5 seeds. Host calibration on 200 seeds must give coverage in [0.93, 0.97]; if it does not, the forecast is shown as uncalibrated or cut.

## Day-one probes and the rung they decide
P1 to P10 (image identity, symbol diff, interposition reach, thread state reads, event delivery, fixed-priority channel under the resource manager layer, runmask, SLM, per-wake cost, log timestamps) run before any counted run. Results are recorded in `docs/ASSUMPTIONS.md`; per-wake cost stays private.
- All pass: rung 0, multi-process, kernel-reported quiescence.
- Thread state reads, fixed-priority channel or runmask fail: rung 1, single member, quiescence means every member is reply-blocked on `/dev/warp`.
- Interposition fails: rung 2, a link-time shim, labelled a mock clock.

## What would make us change the claim
- If the sparse profile cannot reach virtual day 170.67 within 60 real minutes, the run is still shown, labelled a time-lapse of a real run, and no speed claim is made.
- A coverage row is COVERED only with a green on-target test, a red mutant run and a static hit. Anything else is UNCOVERED and listed as a limit.

## 2026-12-11: the forecast method was changed after the rule above (recorded, not pre-registered)
This section records a change after the fact. Nothing above it was edited.
- The first forecast (`7a4ccf2`) was the block bootstrap stated above: the day-20 line fit refitted on 48-hour moving blocks. On the host calibration seeds 0 to 199 its interval covered 86.5% of the failure days, outside the 93% to 97% band (`docs/FORECAST.md`, "Seed split").
- After that result the method was changed (`ecffdf1`): each refit's error is scaled by its own standard error and an independent future residual is added (`docs/FORECAST.md`, "Selected method"). The change was developed and tuned only on separate seeds 10000 to 10199.
- The changed method was then run once on seeds 0 to 199. That is the second use of those seeds: the first use is what showed the first method failed. Result: 187 of 200 (93.5%), inside the band, with a Wilson 95% interval of 89.20% to 96.16% (`evidence/forecast/calibration.json`). The low end is below 93%, so this calibration does not show coverage of at least 93% with confidence, and single forecasts are labelled uncalibrated.
- The on-target rule above (the real failure day inside the interval for 5 of 5 seeds) is unchanged.

## 2026-12-11: the on-target forecast runs (stated before they run)
Appended before any of these runs, and before any forecast was computed for these seeds.
- Seeds 20000, 20001, 20002, 20003 and 20004 (`scenarios/runs/forecast.json`). None was used in forecast development (10000 to 10199) or calibration (0 to 199).
- Each seed is one run on the guest: `ventd --defect table --period-ms 60000 --seed <seed>` (the ward-seeded scenario), launched by `run1.sh` exactly like a counted run (`warp-run --one-thread`, `warpd --admit-only`, format 3 receipt), into `evidence/forecast-on-target/`.
- A run counts only if its log verifies: its events must equal `host/refmodel.py`'s ward-seeded events for that seed (`tools/verify_evidence.py`).
- The forecast is `host/forecast.py` on that run's own log, using only the table samples up to virtual day 20, with 10,000 resamples and the scenario seed as the bootstrap seed (the calibration settings).
- Pass: the run's own failure day lies inside its 95% interval for 5 of 5 seeds. A VOID run or a log that does not verify is a miss. The interval stays labelled uncalibrated (section above).

## 2026-12-11: fresh host forecast calibration (stated before it runs)

- Freeze the existing forecast and host event model. Run `python3 -I docs/forecast-calibration-2026-12-11.py` once after committing this section and its runner. Neither seed range appears in the repo's prior development, calibration, or guest run records.
- Use two host workloads, 200 seeds each, with inclusive seed ranges. Use the existing `ward-seeded` workload on 4186273000 to 4186273199. Use the same model with the transient alarm lifetime changed from 12 to 24 hours on 4186274000 to 4186274199. The second workload checks longer-lived occupancy noise. Keep the other scenario settings fixed. The 24-hour workload is a host-only variant.
- Fit occupancy samples through virtual day 20. Use 48-hour moving blocks, 10,000 draws and the scenario seed as the bootstrap seed. Score a hit if the unrounded interval contains the model's first capacity crossing, including either endpoint. Record any seed with a missing crossing or invalid forecast as a miss with its error.
- Pass only if every seed yields a valid forecast and each workload separately lands in the inclusive 93% to 97% observed coverage band. Report both Wilson 95% intervals as uncertainty about the measured hit rates. Keep the existing uncalibrated labels if either workload fails. This protocol tests only these host workloads.
- Publish every seed's result in `evidence/forecast-fresh-2026-12-11/results.json`, even if the calibration fails. Report both workloads in `docs/FORECAST.md`. Keep the settings after seeing the results and do not use these seeds to tune the forecast or to make a second calibration claim.

## 2026-12-11: counted runs with several processes and threads (stated before they run)
Appended before any of these runs. Nothing above this section changes: the ventd counted runs keep their single-member rules.
- Why. The counted ventd runs are one process with one thread. In development runs with several processes, a member could wake another member after warpd's scan had read it as blocked, and 2 of 5 runs on the fixed rule went VOID. The VOID runs were members exiting: QNX 8.0 closes an exiting process's connections from that process's own thread, with a kernel timeout, and warpd read that as an escaped wait (`docs/lanes/ln-q1.md`).
- What warpd does in these runs. `--hold` stops every member process (`DCMD_PROC_STOP`) before it reads any thread and resumes it after (`DCMD_PROC_RUN`), so each scan is one snapshot of the whole group (probe P11, `evidence/hold-probe/`). In that snapshot a thread blocked on another member (a semaphore, condition variable, mutex, message queue, or a QNX message sent to another member's channel) counts as quiet. A member that is exiting is never stopped and is not quiet. `--admit-only` names each process, and virtual time does not move until all of them have joined. `--closed-group` reports a group that is quiet with nothing due as a stall, and the run is VOID. Equal deadlines are released by member slot, then thread, never by arrival.
- Program and tools. `tests/guest/mp_group` (a test fixture), launched by `engine/guest/run_mp.sh`. warpd gets exactly `--runmask 8 --hold --closed-group`, one `--admit-only <pid>` per process, and `--exit-when-empty`. Each process runs under `warp-run --lib <batch>/libwarp.so --member <n> --events`, with no thread limit. Runner `engine/run_mp_counted.py`, plan `scenarios/runs/mp-counted.json`, receipts `evidence/counted-mp/runs.json`, check `python3 tools/verify_evidence.py --counted-mp evidence/counted-mp/runs.json`.
- Five runs per case, with fresh processes for each run:

| Case | Group | Pass rule, in 5 of 5 runs |
|---|---|---|
| mp-ties | two processes, 20 rounds; in each round both wait for the same virtual instant, and which one reaches warpd first changes from run to run | NO_FAILURE; the members' events are exactly the expected list (`mp_expected` in `tools/verify_evidence.py`); the same normalized event hash in all 5 runs |
| mp-threads | one process with two threads, the same program | the same rule as mp-ties |
| mp-msg | two processes, 10 rounds; the client sends each request with MsgSend and waits for the reply while the server sleeps half a virtual second | the same rule as mp-ties, with `mp_expected('msg', 10)` |
| mp-refuse | two processes; one makes one real timed wait of 3 seconds (`sigtimedwait`, which libwarp does not wrap) | VOID, with exactly one `uncovered` event, for member 1, thread 0, state SIGWAITINFO |
| mp-stall | two processes that each wait for the other after sleeping 1 and 2 virtual seconds (a deadlock) | VOID, with one void event at virtual second 2 that gives the stall reason and both threads blocked in SEM |

- A run counts only with warpd's reader self-test line, the binary re-hash line, the launch above exactly (in its receipt), warpd exit 0, the guest command exit 0, and member exits 0 (mp-ties, mp-threads, mp-msg, mp-refuse) or 137, ended by warpd (mp-stall). Every run is kept, VOID ones included.
- The pass rules use virtual time only. Host load can make a run take longer; it does not enter any rule. Real durations are not recorded.
- What these runs do not show: that every wait a program can make is covered (only libwarp's wrapped calls park; other timed waits are found by sampling), that a member killed by a signal at the moment warpd stops it is always handled, or anything about a group that a process outside it acts on.

## 2026-12-11: how a coverage mutant is built, and the new coverage rows (stated before the runs)
Appended before any coverage run for these rows. The rule above (a green on-target test, a red mutant run and a static hit) is unchanged.
- Until now each row's mutant left out that one wrapper. QNX libc builds some calls on others through its dynamic symbol table: `usleep` calls `nanosleep`, `nanosleep` reaches `TimerTimeout`, `sem_timedwait` calls `sem_timedwait_np`, `select` calls `pselect`. Under `LD_PRELOAD` those inner calls land in libwarp, so a mutant without only the outer wrapper can still run on virtual time, and its red run cannot fail (`evidence/coverage/usleep-red.txt`).
- From now on a row's mutant leaves out the wrapper and every libwarp wrapper that the guest libc's own version of that call can reach: calls through the PLT to wrapped names, followed through libc's local functions, but not through paths that run only when the program is already failing (stack protector, fortify checks, `abort`, `exit`). `tools/libc_chains.py` computes this from `objdump -d` of the guest's `/usr/lib/libc.so.6` (SHA-256 `45462065828552373a22cbbe31bb2909c8b79358c19c82386224ba6e35ff97b0`, `docs/ASSUMPTIONS.md` P1). The result is committed as `docs/coverage-chains.json`, and each row's static file and register row name what its mutant left out.
- A red run with such a mutant shows that the test fails when the call takes libc's real-time path. It does not show that the row's own wrapper is needed: where libc's version reaches another wrapper, that wrapper alone would also keep the call on virtual time. The register says so in each such row.
- The green run is unchanged: the full `libwarp.so`, with each returned time checked exactly.
- Every row is run again at one commit into a new folder, `evidence/coverage-2/`. The files in `evidence/coverage/` stay as they are.
- New rows, and what each test checks:
  - `delay`: the sleep ends at its exact virtual deadline.
  - `TimerTimeout`, `TimerTimeout_r`: the sleep form (`_NTO_TIMEOUT_NANOSLEEP`, which libc's `sleep()` and `delay()` use) ends at its exact virtual deadline; an immediate or already-passed timeout on another kernel call times out at once with the clock unchanged. A timeout still in the future on another kernel call (for example `MsgReceive` after `TimerTimeout`) is passed to the kernel unchanged, so warpd still finds it as an uncovered wait and the run is VOID. That case stays an UNCOVERED row.
  - Timed waits: `sem_timedwait`, `sem_clockwait`, `sem_timedwait_np`, `sem_timedwait_monotonic`, `mq_timedreceive`, `mq_clockreceive`, `mq_timedreceive_monotonic`, `mq_timedsend`, `mq_clocksend`, `mq_timedsend_monotonic`, `poll`, `ppoll`, `select`, `pselect`, `pthread_cond_timedwait` and `pthread_cond_clockwait`. Each test checks that a wait that cannot be satisfied times out exactly at its virtual deadline, and, where the object can already be ready (a posted semaphore, a queued message, a queue with room, readable data), that the wait returns at once with the clock unchanged.
- How the timed waits work, and their limit: libwarp tries the call without blocking; if it would block, the thread parks on warpd until the virtual deadline and tries once more. This is exact for single-thread members, the counted shape. Something another process makes ready during the wait is seen at the deadline, not at once.

## 2026-12-11: changes to the coverage section above, made before any of its runs were committed
Appended after a second-model review, before the committed coverage runs. Nothing above was edited.
- A `TimerTimeout` or `TimerTimeout_r` timeout still in the future on another kernel call is now passed to the kernel as a relative timeout of the virtual time left, not unchanged: an absolute virtual deadline means nothing to the kernel's real clock. That wait still runs on real time; warpd voids the run if a scan sees the armed kernel timeout, and a short one can end unseen. It stays an UNCOVERED row.
- Tests added to the rows above: `TimerTimeout` and `TimerTimeout_r` also check that a timeout armed and not yet used does not cut a sleep short, and that an absolute `CLOCK_REALTIME` deadline already past on the virtual clock (warpd `--epoch` at 2100, far ahead of the real clock) times out at once; `ppoll` and `pselect` also check that a virtual timer's signal ends the wait with EINTR when the caller's mask lets it through, and waits to the deadline when the mask blocks it; the condition-variable tests also check, from a signal handler, that the mutex is free while the waiter waits. A test that cannot set itself up now exits 2, which is neither a pass nor a red run's FAIL.
- The register format is `longnight-coverage/2`: each COVERED row names what its mutant left out, and `tools/verify_evidence.py --coverage` checks that against `docs/coverage-chains.json` and the static file.

## 2026-12-11: the real-program runs (stated before they run)
Appended before any of these runs.
- Program: coreMQTT (https://github.com/FreeRTOS/coreMQTT, MIT licence), unmodified upstream source at `v2.2.0` (commit `59c8c4c32e1b1d2c5c3155e67171c53d34c93a87`) and at `v2.3.0` (commit `3f4cedc1ad027d76b2f00c2f83481b212b7a8632`), each file pinned by its git blob id in `realprog/coremqtt/pins.json`. Our only code in the program is `realprog/coremqtt/glue/mqtt_uptime.c`.
- The documented bug: issue #286, "sendBuffer may fail because of tick timer rollover". `sendBuffer()` in `v2.2.0` sets `timeoutMs = getTime() + MQTT_SEND_TIMEOUT_MS` (20,000 ms) and gives up when `getTime() >= timeoutMs`; with a 32-bit millisecond `getTime()`, a send that starts in the last 20,000 ms before the count wraps gives up after its first partial write. Fixed by pull request #288 (commit `e40e9a32d6a24401f4f46fc32da62409a948c5ab`), first released in `v2.3.0`.
- The glue: `getTime()` is milliseconds since the program started, from `CLOCK_MONOTONIC`, in 32 bits; an in-process broker answers CONNECT with CONNACK and PINGREQ with PINGRESP; the transport's `send()` takes at most one byte per call, the way a TCP socket with a full send buffer takes a partial write (the bug needs a partial write; this choice is ours and is stated wherever the result is shown); the client connects with a 10 s keep-alive and calls `MQTT_ProcessLoop()` once per second of uptime. Its time calls are `clock_gettime` and `clock_nanosleep` only; `tools/surface_check.py` must pass on both binaries before the runs, and its output is kept with them.
- Expected from the code, not yet observed: coreMQTT sends a PINGREQ every 10 s of uptime; the bug's span is uptime 4,294,947,296 ms to 4,294,967,295 ms (virtual day 49.710038 to 49.710270); the first PINGREQ in it is at 4,294,950,000 ms (day 49.710069).
- Runs (`realprog/runs.json`): 5 with `mqtt-uptime-v2.2.0 --days 100` (case `mqtt-v2.2.0`) and 5 with `mqtt-uptime-v2.3.0 --days 100` (case `mqtt-v2.3.0`), each a fresh process launched like a counted run (`warpd --admit-only`, `warp-run --one-thread --events`, binaries re-hashed before each launch), logs and receipts in `evidence/real-program/coremqtt/`.
- Pass rules, checked by `tools/verify_realprog.py`: `v2.2.0`: a `fail` event (`MQTT_ProcessLoop` failed, status `MQTTSendFailed`) at a virtual day in [49.710038, 49.710270] with `getTime()` in [4,294,947,296, 4,294,967,295], the program exiting 3, in 5 of 5 runs. `v2.3.0`: no `fail` event and a `horizon` event at day 100 (past two wraps of the 32-bit count), the program exiting 0, in 5 of 5 runs. Both: warpd exits 0, one member and one thread, and the normalized event log has the same SHA-256 in all 5 runs of the case. A VOID run, or one that does not verify, is a miss.
