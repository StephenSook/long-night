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
