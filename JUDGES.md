# Long Night for judges: three minutes, no QNX setup

Category: Developer Tooling & Host Tools. Also entered for Best Codelab / Tutorial: [the codelab](docs/codelab/keep-a-qnx-service-alive-with-slm.md), open as a pull request to QNX: [qnx/codelabs #137](https://github.com/qnx/codelabs/pull/137).

## 1. What it is (20 seconds)

Engineers who keep ventilators running can watch a ventilator-style program live months on QNX 8.0 in a QEMU virtual machine and see the virtual day it breaks. Two planted defects fail on virtual days 170.67 and 248.55. Each gave the same failure day and the same event hash in 5 of 5 runs. In a separate recorded bench, SLM restarted the aged copy after the planted alarm-table fault. The real-time copy kept its process ID (PID) with zero restarts. The public site replays those records and lets you check 15 guest logs. Only cases marked COVERED in `docs/coverage.json` are supported. Prototype, not for real-world use.

![Three screens of the Long Night site, replaying recorded QNX guest runs: the uptime clock on the planted failure day, the twin panel with the real-time and virtual-time copies, and the evidence page with 5 of 5 PASS for both planted defects](docs/devpost/inline-1-screens.png)

We also ran a real open-source MQTT client library, coreMQTT, unmodified, under Long Night. Its documented bug (coreMQTT issue #286) broke keep-alive at virtual day 49.710069 of uptime in 5 of 5 runs. The release with the upstream fix ran to day 100 in 5 of 5. Our glue supplies a clock and an in-process broker. Our test transport accepts one byte per call to force the partial write this bug needs.

![How it works on QNX 8.0. A diagram: ventd, the QNX kernel and SLM lead into warpd at /dev/warp. warpd leads to the run log and to slog2. The run log leads to the twin panel and the verifier.](docs/devpost/inline-4-architecture.png)

## 2. Watch (1 minute)

[![Watch the Long Night film on YouTube](docs/devpost/youtube-thumbnail.jpg)](https://www.youtube.com/watch?v=3b-oHR1xlDc)

- **[Watch the film](https://www.youtube.com/watch?v=3b-oHR1xlDc) (2 min 46 s).** Short on time? Watch 0:37 to 1:08, one uncut take.
- Site: https://long-night-web.vercel.app (on `/evidence` your browser checks the 15 counted `ventd` logs and the page lists the Python checks for the other sets). The twin panel at `/panel` replays a recorded bench from the QNX guest.

## 3. Check it without QNX (1 minute)

We recommend Python 3.11 or later. Use a full Git clone because several checks read the commit history. The number of evidence commits in the PREREG line grows as evidence is added. The line must end in PASS.

```sh
git clone https://github.com/StephenSook/long-night.git
cd long-night
```

**The counted runs.** The 15 logs cover two planted defects and the clean control (both defects off). All three cases use the same executable. Each log must match its runner receipt. Each defect must fail inside the window in `docs/PREREG.md`. Each clean run reaches virtual day 3,652 without failure. The 5 runs per case must have the same normalized event hash.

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

**Several processes and threads.** With `warpd --hold`, warpd stops every member process before it reads any thread, so a scan in which each thread reads as quiet shows the whole group was quiet together when the last member stopped. 25 counted runs, 5 per case, under their own PREREG section, committed before the code they ran: two processes whose deadlines tie (mp-ties), one process with two threads (mp-threads), two processes passing QNX messages (mp-msg), a real timed wait that must make the run VOID (mp-refuse), and a deadlock that must be reported as a stall (mp-stall). The check binds each log to its receipt and its exact launch, and checks in git history that the PREREG section was committed before each run's code.

```sh
python3 -I tools/verify_evidence.py --counted-mp evidence/counted-mp/runs.json; echo "exit $?"
```

```text
mp-ties 5/5 meet the rule (want 5); hashes identical: PASS
mp-threads 5/5 meet the rule (want 5); hashes identical: PASS
mp-msg 5/5 meet the rule (want 5); hashes identical: PASS
mp-refuse 5/5 meet the rule (want 5); hashes identical: PASS
mp-stall 5/5 meet the rule (want 5); hashes identical: PASS
verdict: PASS
exit 0
```

**A real program.** coreMQTT `v2.2.0` and `v2.3.0`, upstream source pinned file by file (`realprog/coremqtt/pins.json`), 5 runs each, each set to run to virtual day 100. The rule, committed before the logs: `v2.2.0` fails inside the bug's span of day 49.710038 to 49.710270, `v2.3.0` reaches day 100 with no failure, one hash per release. Our test transport accepts one byte per call to force the partial write this bug needs. The check also reads each run's launch transcript and the surface check of both binaries.

```sh
python3 -I tools/verify_realprog.py; echo "exit $?"
```

```text
mqtt-v2.2.0: 5 runs, 1 hash(es), failure day [49.710069]: PASS
mqtt-v2.3.0: 5 runs, 1 hash(es): PASS
surface_check: PASS
prereg: PASS
verdict: PASS
exit 0
```

**The coverage register.** 49 rows. Each of the 33 COVERED rows needs a green run on the guest, a red run with a mutant library that leaves out the wrapper and the libc call chain it reaches, and a static check of both libraries. The other 16 rows are UNCOVERED, each with its reason.

```sh
python3 -I tools/verify_evidence.py --coverage docs/coverage.json; echo "exit $?"
```

```text
coverage: checked 49 wrapper row(s), 33 COVERED: PASS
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

**The rules came first.** `docs/PREREG.md` is append-only. This walks the git history and fails if any commit changed or removed one of its lines, or if any evidence file was added in a commit that does not come after its first commit. It checks commit order, not clock time.

```sh
python3 -I tools/verify_evidence.py --prereg; echo "exit $?"
```

```text
prereg: 39a1f5552214 precedes 95 evidence commit(s): PASS
verdict: PASS
exit 0
```

**Tamper with one tick.** This moves the 2 records stamped at the first virtual hour (an `alarm_add` and a `table_used`) in one table log 1 ns later. The log no longer matches its own event hash, so that run is rejected and the verdict is FAIL. A log whose hash was also rewritten would still fail against its receipt (`log_sha256` in `runs.json`).

```sh
python3 -I -c 'import pathlib; p = sorted(pathlib.Path("evidence/counted-3/table").glob("*.jsonl"))[0]; s = p.read_text(); n = s.count(":3600000000000}"); p.write_text(s.replace(":3600000000000}", ":3600000000001}")); print("moved", n, "records at the first virtual hour 1 ns later in", p)'
python3 -I tools/verify_evidence.py --counted --runs evidence/counted-3/runs.json evidence/counted-3/*/*.jsonl; echo "exit $?"
git checkout -- evidence/counted-3
```

```text
moved 2 records at the first virtual hour 1 ns later in evidence/counted-3/table/table-1-20261211T053400Z.jsonl
evidence/counted-3/table/table-1-20261211T053400Z.jsonl: FAIL (normalized_sha256 mismatch)
none 5/5 meet duration rule; hashes identical: PASS
table 4/4 in window; hashes identical, expected 5 runs, 1 rejected: FAIL
wrap 5/5 in window; hashes identical: PASS
verdict: FAIL
exit 1
```

The last command puts the log back.

**Planted failures.** [docs/PLANTED.md](docs/PLANTED.md) lists the 13 failures we planned to plant, each with its red log and its green log, or MISSING and why.

## 4. Where QNX lives

Each row names the code and a log from the QNX 8.0 guest. `docs/QNX-MAP.md` has the full map.

| Feature | File and function | Evidence log |
|---|---|---|
| Message passing with a deferred reply | `libwarp/warp_core.c` `warp_park()`; `engine/warpd/main.cpp` `on_park()` (`_RESMGR_NOREPLY`), `release_one()` and `reply_park()` (`MsgReply`) | `evidence/counted-3/` (runs that use it) |
| Resource manager `/dev/warp` | `engine/warpd/main.cpp` `main()` (`resmgr_attach`), `on_read()`, `on_write()`, `on_devctl()` | `evidence/planted/planted-warp-lost-20261211T023923Z.devwarp.txt` |
| Channel flags, and a supported call that finds the clock server gone reports WARP LOST | `engine/warpd/main.cpp` `main()` (`_NTO_CHF_FIXED_PRIORITY`, `_NTO_CHF_UNBLOCK`, `_NTO_CHF_DISCONNECT`), `on_unblock()`, `on_close_ocb()`; `libwarp/warp_core.c` `warp_lost()` | `evidence/planted/planted-warp-lost-20261211T023923Z.jsonl` |
| Thread state from the kernel | `engine/warpd/main.cpp` `tid_status()` (`devctl(DCMD_PROC_TIDSTATUS)`), `group_quiet()`, `thread_quiet()` | `evidence/planted/planted-timed-reply-20261211T023048Z.jsonl`, `evidence/serial/boot-to-verdict-20261211T035023Z.log` |
| Process stop for a one-snapshot scan (`--hold`) | `engine/warpd/main.cpp` `hold_member()` (`DCMD_PROC_STOP`), `resume_member()` (`DCMD_PROC_RUN`), `release_debugger()`; probe `probes/p11_hold.c` | `evidence/hold-probe/`, `evidence/counted-mp/` |
| Supported sleep forms and immediate timeouts use virtual time | `libwarp/warp_tt.c` `TimerTimeout()`, `TimerTimeout_r()` | `evidence/coverage-3/TimerTimeout-green.txt`, `evidence/coverage-3/TimerTimeout-red.txt` |
| Read-only clock page and timer events | `engine/warpd/main.cpp` `on_hello()` (`shm_create_handle`) and `release_one()` (`MsgDeliverEvent`); `libwarp/warp_core.c` (`shm_open_handle`, `PROT_READ` `mmap`); `libwarp/warp_timer.c` `timer_create()` (`MsgRegisterEvent`) | `evidence/coverage/` |
| Library interposition | `engine/warp-run/warp-run.c` `main()` (`LD_PRELOAD`, `RLIMIT_NTHR`) | `evidence/counted-3/` |
| Ability drop for the aged copy | `engine/warp-run/warp-run.c` `drop_abilities()` (`procmgr_ability`, denied and locked through exec) | `evidence/ability/ability-20261211T191428Z/` (green and red) |
| SLM, priorities, CPU affinity, watchdog | `config/slm/longnight.xml`; `ThreadCtl(_NTO_TCTL_RUNMASK)` in `main()` of `warpd`, `lnwatch` and `lnbridge`; `engine/lnwatch/main.cpp` `arm_pulse_timer()` | `evidence/bench/`; `evidence/film/ln-t1-20261211T073206Z/` (`pidin`); `evidence/bench-faults/` (SLM restarts the watchdog, the bridge and the real-time copy) |
| slog2 | `engine/include/ln_slog.h` `ln_slog_open()` (`slog2_register`), `ln_slog()`; called by warpd and lnwatch | `evidence/twin-bench/twin-fkey-20261211T195712Z/slog2.txt` |
| Event stream for the panel | `engine/lnbridge/main.cpp` `main()`, `refresh_fault()`, `tick_forecast()` | `evidence/film/ln-t1-20261211T073206Z/frames.jsonl`; `evidence/twin-bench/twin-fkey-20261211T195712Z/frames.jsonl` (the fault record with its event hash and forecast) |
| F requests the fixed build for the next start | `web/site/src/panel.ts` `pressF()`, `engine/lnbridge/main.cpp` `start_swap()`, `engine/warpctl/warpctl.c` (`DCMD_WARP_SWAP`), `engine/warpd/main.cpp` `on_swap()` | [Panel answers](evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/browser/answers.json) and [guest log](evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/slog2.txt) |
| Our own boot image | `tools/build_ifs_ln.py` (`mkifs`); `engine/longnight/main.cpp` `check_image()`, `check_wait()`, `check_threads()` | `evidence/boot/boot-pass-20261211T200722Z/check.txt`; reds in `evidence/boot/` |

### Check the F key without a guest

The public site opens on replay and never sends F. In the local live panel, the operator presses F or clicks "Run the fixed build (F)". With `--wait-for-f`, the bench waits for that press.

Open the [recorded development run](evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/). Playwright drove the live panel in this test.

- [Browser answers](evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/browser/answers.json). The bridge refused the missing token and the wrong token (403 each). It accepted the bench token at virtual day 25.534722 (200).
- [Guest log](evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/slog2.txt). The planted alarm-table fault came later, on virtual day 170.666667.
- [Panel frames](evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/frames.jsonl). SLM restarted the aged copy into [the fixed build](evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/aged.builds). The SHA-256 prefix changed from `874e24e4a154` to `bef66bcd220d`. The restart count rose from 0 to 1.
- [Run checks](evidence/fkey-panel/runs.json). The fixed build reached virtual day 3,652 with `NO_FAILURE`.

In earlier development runs, [the bench sent the request itself](evidence/twin-bench/twin-fkey-20261211T195712Z/fkey.json). [Without a request](evidence/twin-bench/twin-nofkey-20261211T192416Z/), the faulty build failed again on the same virtual day.

## 5. What is not claimed

- **Not a medical device, and a prototype.** `ventd` is a ventilator-style test program with planted defects. Long Night is not for real-world use. It runs on QNX 8.0 in QEMU on a Mac and has not been run on hardware.
- **Groups with several processes or threads.** The counted `ventd` runs have one process with one thread. The multi-process counted runs cover the five cases above, run with `warpd --hold`. A group that a process outside it acts on is not covered: an outside post or message can wake a member after the scan. Without `--hold`, runs with more processes or threads are development runs and are never counted (`docs/ASSUMPTIONS.md`, "Engine limits").
- **Unsupported cases.** [The coverage register](docs/coverage.json) lists 49 entries. 33 clock, timer and wait calls are tested and pass on QNX 8.0. The other 16 entries are listed as not supported. If a scan detects an unsupported kernel timeout, warpd marks the run VOID. A short timeout can escape the scan.
- **One real program, one bug.** We reproduced one documented coreMQTT bug. Our test transport accepts one byte per call to force the partial write this bug needs.
- **Recorded before the last merges.** The coreMQTT runs were recorded at code `4cda82c`, before the multi-process warpd changes were merged. The counted `ventd` runs are at `3b3932f`, the multi-process runs at `370457d` and the coverage register at `06e6701`. On 2026-12-14, after the last code fixes, we ran the `ventd`, multi-process, forecast and coreMQTT cases again, and every event hash was the same as in the published sets ([re-check](evidence/final-check-20261214/README.md), not a counted set). Each set's receipts name the code it ran at.
- **The forecast is not calibrated by these runs.** 5 of 5 is the pass rule written in `docs/PREREG.md` before the runs. Five runs do not calibrate a 95% interval. A fresh host calibration met the coverage band for one workload and fell below it for the other (`docs/FORECAST.md`), so the interval stays labelled uncalibrated.
- **The benches are not counted.** The twin bench under SLM, the boot check and the planted failures are development runs.
- **Clocks.** Failure days use the program's virtual clock. Public logs carry wall-clock start metadata.

## 6. Where to look for each criterion

| Criterion | Where to look |
|---|---|
| Technological Implementation | [The QNX map](docs/QNX-MAP.md) ties each QNX 8.0 feature to my code and to a log from the guest. |
| Design | [The replay](https://long-night-web.vercel.app/#run) shows the day it breaks. [The evidence page](https://long-night-web.vercel.app/evidence) checks 15 guest logs in your browser. |
| Potential Impact | [A 2023 US recall](https://www.fda.gov/medical-devices/medical-device-recalls-and-early-alerts/hamilton-medical-inc-recalls-hamilton-c1-c2-c3-t1-ventilators-software-issues-may-cause-ventilators) covered 21,429 ventilators. The fault could occur after more than 91 days without a restart in neonatal use. [A 2015 FAA directive](https://www.federalregister.gov/documents/2015/05/01/2015-10066/airworthiness-directives-the-boeing-company-airplanes) describes a counter that overflows after 248 days of power. I never tested those machines. |
| Innovation & AI Creativity | My clock holds a QNX reply until the virtual moment comes. It also ran [a real library to its real bug](evidence/real-program/coremqtt/), on a test connection that accepts one byte per call. [The prior art](docs/PRIOR-ART.md) says what came before. No AI runs inside Long Night. I used Claude Code and Codex to write and review code. |
