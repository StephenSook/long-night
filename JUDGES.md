# Long Night for judges: three minutes, no QNX setup

## 1. What it is (20 seconds)

Engineers who keep ventilators running can watch a ventilator-style program live months in a QNX guest and see the virtual day it breaks, while a real-time copy keeps going. The engine runs our own single-threaded test program, `ventd`, and supports only the calls marked COVERED in `docs/coverage.json`. This demonstration uses planted faults in a ventilator-style test program, `ventd`, which is not a medical device.

## 2. Watch (1 minute)

- Film: [FILM]
- Site: https://long-night-web.vercel.app (the twin panel is at `/panel`, the logs at `/evidence`).

## 3. Check it without QNX (1 minute)

You need Python 3 and git, nothing else. On 2026-12-11 we ran every command below from a fresh clone on a Mac (Python 3.14.7) and on Linux (the `python:3.12` Docker image, Python 3.12.16, aarch64). Both printed exactly the output shown.

```sh
git clone https://github.com/StephenSook/long-night.git
cd long-night
```

**The counted runs.** This reads all 15 counted logs from the QNX guest: 5 with the alarm-table defect, 5 with the counter-wrap defect, 5 with both defects fixed. Each log must match its runner receipt. Each defect run must fail inside the window written in `docs/PREREG.md` before the runs, and each run with both fixes must pass virtual day 3,652 without a failure. The 5 runs of each case must have the same normalized event hash.

```sh
python3 -I tools/verify_evidence.py --counted --runs evidence/counted-3/runs.json evidence/counted-3/*/*.jsonl; echo "exit $?"
```

```text
none 5/5 meet duration rule; hashes identical: PASS
table 5/5 in window; hashes identical: PASS
wrap 5/5 in window; hashes identical: PASS
verdict: PASS
exit 0
```

**The forecast.** Five seeds were fixed in `docs/PREREG.md` before these runs. Each seed moves the day the alarm table fills. For each log, the check recomputes a forecast from the log's first 20 virtual days only, and checks that the run's own failure day lies inside the forecast's 95% interval.

```sh
python3 -I tools/verify_evidence.py --forecast evidence/forecast-on-target/runs.json; echo "exit $?"
```

```text
seed 20000: failure day 170.416667 inside [169.753311, 171.180643]: PASS
seed 20001: failure day 170.583333 inside [169.599861, 171.204407]: PASS
seed 20002: failure day 170.583333 inside [170.250759, 171.118365]: PASS
seed 20003: failure day 170.5 inside [169.911103, 170.90845]: PASS
seed 20004: failure day 170.583333 inside [169.686447, 170.807188]: PASS
forecast 5/5 failure days inside their 95% interval: PASS
verdict: PASS
exit 0
```

**Tamper with one tick.** This moves the first virtual hour of one table log 1 ns later. The log no longer matches its own event hash, so that run is rejected and the verdict is FAIL. A log whose hash was also rewritten would still fail against its receipt (`log_sha256` in `runs.json`).

```sh
python3 -I -c 'import pathlib; p = sorted(pathlib.Path("evidence/counted-3/table").glob("*.jsonl"))[0]; s = p.read_text(); p.write_text(s.replace(":3600000000000}", ":3600000000001}")); print("moved the first virtual hour 1 ns later in", p)'
python3 -I tools/verify_evidence.py --counted --runs evidence/counted-3/runs.json evidence/counted-3/*/*.jsonl; echo "exit $?"
git checkout -- evidence/counted-3
```

```text
moved the first virtual hour 1 ns later in evidence/counted-3/table/table-1-20261211T053400Z.jsonl
evidence/counted-3/table/table-1-20261211T053400Z.jsonl: FAIL (normalized_sha256 mismatch)
none 5/5 meet duration rule; hashes identical: PASS
table 4/4 in window; hashes identical, expected 5 runs, 1 rejected: FAIL
wrap 5/5 in window; hashes identical: PASS
verdict: FAIL
exit 1
```

The last command puts the log back.

## 4. Where QNX lives

Each row names the code and a log from the QNX 8.0 guest. `docs/QNX-MAP.md` has the full map.

| Feature | File and function | Evidence log |
|---|---|---|
| Message passing with a deferred reply | `libwarp/warp_core.c` `warp_park()`; `engine/warpd/main.cpp` `on_park()` (`_RESMGR_NOREPLY`), `release_one()` and `reply_park()` (`MsgReply`) | `evidence/counted-3/` (runs that use it) |
| Resource manager `/dev/warp` | `engine/warpd/main.cpp` `main()` (`resmgr_attach`), `on_read()`, `on_write()`, `on_devctl()` | `evidence/planted/planted-warp-lost-20261211T023923Z.devwarp.txt` |
| Channel flags, and a supported call that finds the clock server gone reports WARP LOST | `engine/warpd/main.cpp` `main()` (`_NTO_CHF_FIXED_PRIORITY`, `_NTO_CHF_UNBLOCK`, `_NTO_CHF_DISCONNECT`), `on_unblock()`, `on_close_ocb()`; `libwarp/warp_core.c` `warp_lost()` | `evidence/planted/planted-warp-lost-20261211T023923Z.jsonl` |
| Thread state from the kernel | `engine/warpd/main.cpp` `tid_status()` (`devctl(DCMD_PROC_TIDSTATUS)`), `group_quiet()`, `thread_quiet()` | `evidence/planted/planted-timed-reply-20261211T023048Z.jsonl`, `evidence/serial/boot-to-verdict-20261211T035023Z.log` |
| Read-only clock page and timer events | `engine/warpd/main.cpp` `on_hello()` (`shm_create_handle`) and `release_one()` (`MsgDeliverEvent`); `libwarp/warp_core.c` (`shm_open_handle`, `PROT_READ` `mmap`); `libwarp/warp_timer.c` `timer_create()` (`MsgRegisterEvent`) | `evidence/coverage/` |
| Library interposition | `engine/warp-run/warp-run.c` `main()` (`LD_PRELOAD`, `RLIMIT_NTHR`) | `evidence/counted-3/` |
| SLM, priorities, CPU affinity, watchdog | `config/slm/longnight.xml`; `ThreadCtl(_NTO_TCTL_RUNMASK)` in `main()` of `warpd`, `lnwatch` and `lnbridge`; `engine/lnwatch/main.cpp` `arm_pulse_timer()` | `evidence/bench/`; `evidence/film/ln-t1-20261211T073206Z/` (`pidin`) |
| Event stream for the panel | `engine/lnbridge/main.cpp` `main()` | `evidence/film/ln-t1-20261211T073206Z/frames.jsonl` |

## 5. What is not claimed

- **Not a medical device, and a prototype.** `ventd` is a ventilator-style test program with planted defects. Long Night is not for real-world use. It runs on QNX 8.0 in QEMU on a Mac and has not been run on hardware.
- **Multi-member runs.** Counted runs have one process with one thread. Runs with more processes or threads are development runs, are never counted, and we claim nothing about them (`docs/ASSUMPTIONS.md`, "Engine limits").
- **Uncovered calls.** 13 of the 26 entries in `docs/coverage.json` are UNCOVERED, for example `TimerTimeout`, `ClockCycles`, `alarm`, `setitimer` and direct reads of the system page. A program that uses them is outside what we show. A wait under a real kernel timeout is found by sampling, so a short one can be missed.
- **The forecast is not calibrated by these runs.** 5 of 5 is the pass rule written in `docs/PREREG.md` before the runs. Five runs do not calibrate a 95% interval.
- **The bench is not counted.** The twin bench under SLM is a development run.
- **Clocks.** Failure days use the test program's virtual clock. Public logs carry wall-clock start metadata.
