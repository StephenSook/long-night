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
