# Long Night

**Judges:** start with [JUDGES.md](JUDGES.md), three minutes with no QNX setup.

Engineers who keep ventilators running can watch a ventilator-style program live months in a QNX guest and see the virtual day it breaks, while a real-time copy keeps going. The engine runs our own single-threaded test program, `ventd`, and supports only the calls marked COVERED in `docs/coverage.json`. The demonstration uses planted faults in a ventilator-style test program, `ventd`, which is not a medical device.

Built on QNX 8.0. A development and test tool, prototype, not for real-world use: it runs on QNX in QEMU on a Mac. The real long soak still runs for sign-off.

`warpd`, a QNX resource manager, gives an unmodified program a virtual clock through `libwarp.so` (loaded with `LD_PRELOAD`). warpd moves the clock to the next virtual deadline only after a scan of the kernel's thread states shows each thread it watches in a wait warpd accepts. See [the pre-registration](docs/PREREG.md) for the pass rules, each committed before the evidence it governs.

## What runs today

Each item names its committed evidence and the command that checks it. The checks need only Python 3.11 or later (the system Python 3.9 on a Mac fails them) and a full `git clone` of this repository, no QNX (step 1 of "Build and run").

1. **Counted `ventd` runs.** One process with one thread, without `--hold`. Our demo service `ventd` fails on virtual day 170.666667 with its alarm-table defect and on day 248.551389 with its counter-wrap defect, and runs 3,652 days clean with both fixed. Each case gave the same result and the same normalized event hash in 5 of 5 runs. Evidence: `evidence/counted-3/` (code `3b3932f`; the earlier set `evidence/counted-2/` predates the launch guards and is kept as history). Check: `python3 -B -I tools/verify_evidence.py --counted --runs evidence/counted-3/runs.json evidence/counted-3/*/*.jsonl`.
2. **Counted runs with several processes and threads.** With `warpd --hold`, warpd stops every member process (`DCMD_PROC_STOP`) before it reads any thread, so a scan in which each thread reads as quiet shows the whole group was quiet together when the last member stopped, and a thread blocked on another member counts as quiet. Under their own PREREG section, written before the runs: two processes, one process with two threads, and two processes passing QNX messages each logged the expected events with one hash in 5 of 5 runs; a real timed wait made the run VOID in 5 of 5; a deadlock was reported as a stall in 5 of 5. Evidence: `evidence/counted-mp/` (25 runs, code `370457d`). Check: `python3 -B -I tools/verify_evidence.py --counted-mp evidence/counted-mp/runs.json`. Limits: `docs/ASSUMPTIONS.md`, "Engine limits".
3. **A real program: coreMQTT.** We ran an open-source MQTT client library, coreMQTT from the FreeRTOS project, unmodified, under Long Night. Its documented bug (coreMQTT issue #286, fixed in `v2.3.0`) broke keep-alive at virtual day 49.710069 of uptime in 5 of 5 runs of `v2.2.0`, the day predicted from the code before the runs. `v2.3.0`, the release with the upstream fix, ran to day 100 in 5 of 5. One normalized hash per release. Our glue gives it a clock, an in-process broker and a transport that accepts at most one byte per send call. That is our choice: it makes each send incomplete after its first call, which the bug needs. Evidence: `evidence/real-program/coremqtt/` (code `4cda82c`); the upstream source, pinned file by file, is in `realprog/coremqtt/`, and our only code in the program is `realprog/coremqtt/glue/mqtt_uptime.c`. Check: `python3 -B -I tools/verify_realprog.py`.
4. **The coverage register.** `docs/coverage.json` has 49 rows. 33 are COVERED: each has a green run on the guest, a red run with a mutant library that leaves out the wrapper and the libc call chain it reaches, and a static check that the library exports those wrappers and the mutant does not. 16 are UNCOVERED, each with its reason, for example `TimerTimeout` with a future deadline on another kernel call, `pthread_mutex_timedlock`, `sigtimedwait`, `ClockCycles`, `alarm`, `setitimer` and direct reads of the system page. Evidence: `evidence/coverage-2/` (code `4cda82c`). Check: `python3 -B -I tools/verify_evidence.py --coverage docs/coverage.json`.
5. **The forecast.** Five seeds fixed before the runs move the day the alarm table fills. For each log, a forecast from its first 20 virtual days put the run's own failure day inside its 95% interval, 5 of 5. Evidence: `evidence/forecast-on-target/`. Check: `python3 -B -I tools/verify_evidence.py --forecast evidence/forecast-on-target/runs.json`. A fresh host calibration, with its protocol committed before the run, met the coverage band for one workload and fell below it for the other (`docs/FORECAST.md`), so the interval stays labelled uncalibrated.
6. **The rules came first.** `docs/PREREG.md` is append-only. The check walks the git history and fails if any commit changed or removed a line of it, or if any file under `evidence/` was added before its first commit. These are checks of git commit order. The counted-mp check also requires its dated PREREG section to be committed before the code its runs used, and the coreMQTT check requires its section and run plan to be committed before each commit that added a log. Check: `python3 -B -I tools/verify_evidence.py --prereg`.
7. **The twin bench on the guest** (`tests/guest/bench.py`, development runs, never counted). A real-time copy and an aged copy of the same `ventd` file run side by side under our own SLM configuration, with a watchdog on a private pulse timer and `lnbridge`, which serves a read-only event stream to the panel and, in the twin bench, a separate F-key endpoint. The aged copy wakes once a virtual minute under libwarp; the real-time copy wakes on the real clock (`config/bench/start-rt.sh`, `config/bench/start-aged.sh`). When the aged copy failed on its virtual day 170.666667, SLM restarted it and the real-time copy kept its PID with zero restarts (`evidence/bench/`). In the twin bench with the F key, `warpctl swap-fixed` asked warpd for the fixed build at the next start, SLM restarted the aged copy into `ventd-fixed`, and it reached its 3,652-day horizon; without F the restart ran the faulty build and failed on the same day. The fault card carries the run's event hash, the same as the five counted alarm-table runs, and a forecast the guest computed before the fault from the run's samples through virtual day 20, labelled uncalibrated. Evidence: `evidence/twin-bench/`. SLM also restarts the watchdog, the bridge and the real-time copy if one is killed; with `repair none` each stays down (`evidence/bench-faults/`). The aged copy runs with its process-manager abilities dropped and locked: on the guest, attaching a second clock path and raising its thread limit fail with EPERM (`evidence/ability/`). warpd and lnwatch write our own events to slog2, committed without slog2's timestamps.
8. **Our own boot image** (`tools/build_ifs_ln.py`). A cold boot starts our own SLM instance, which brings up warpd, the watchdog, both copies and the bridge from `/proc/boot`. `longnight check` exits 0 only when every file the image's manifest lists matches its hash, `/dev/warp` exists, one supported wait works end to end through a private warpd, and the thread-state self-test passes. Green and two reds: `evidence/boot/`.
9. **Planted failures, red next to green** (development runs, `evidence/planted-q1/`). With the quiescence check turned off (`--no-quiescence-check`), a ping-pong fixture under `--hold` logs an ORDER VIOLATION and the run is VOID in 5 of 5; with the check on it passes in 5 of 5. Releasing equal deadlines by real arrival (`--real-clock-ties`) gave 9 different hashes in the 9 runs that logged their events (a tenth logged none), against one hash in 10 runs with the counted rule. 600 short-lived members logged 7 `uncovered` waits under the warpd before the exit fix, and none after it.
10. **The site** replays and checks the 15 counted guest logs in the browser by default; the host model is a labelled toggle. `/panel` replays a recorded twin bench from the guest.

The lane notes in `docs/lanes/` give file and function, red and green logs, and what is still not done, for each item.

## Where QNX lives

Each line names the code and a log of it running on the QNX 8.0 guest. `docs/QNX-MAP.md` has the full table, with the status of every row.

- **Message passing, deferred reply:** `libwarp/warp_core.c` `warp_park()` sends `devctl(DCMD_WARP_PARK)` to `/dev/warp`. `engine/warpd/main.cpp` `on_park()` returns `_RESMGR_NOREPLY`, so the caller stays blocked, and `release_one()` and `reply_park()` answer with `MsgReply` when its queued deadline is due. Logs: `evidence/counted-3/` (the `ventd` events that result).
- **Resource manager `/dev/warp`:** `engine/warpd/main.cpp` `main()` (`resmgr_attach`), `on_read()`, `on_write()` and `on_devctl()`. Log: `evidence/planted/planted-warp-lost-20261211T023923Z.devwarp.txt`.
- **Channel flags:** warpd's `main()` creates its channel with `_NTO_CHF_FIXED_PRIORITY`, `_NTO_CHF_UNBLOCK` and `_NTO_CHF_DISCONNECT` (`on_unblock()`, `on_close_ocb()`). A supported operation that detects clock-server loss can report WARP LOST and exit (`libwarp/warp_core.c` `warp_lost()`). Log: `evidence/planted/planted-warp-lost-20261211T023923Z.jsonl`.
- **Thread state from the kernel:** `devctl(DCMD_PROC_TIDSTATUS)` in `tid_status()`, read by `group_quiet()` and `thread_quiet()`, so the clock moves only after the kernel reports a wait warpd accepts. Logs: `evidence/planted/planted-timed-reply-20261211T023048Z.jsonl`, `evidence/serial/boot-to-verdict-20261211T035023Z.log`.
- **Process stop for a one-snapshot scan:** `devctl(DCMD_PROC_STOP)` and `DCMD_PROC_RUN` in `hold_member()` and `resume_member()`, used by `group_quiet()` with `--hold`; probe P11 in `probes/p11_hold.c`. Logs: `evidence/hold-probe/`, `evidence/counted-mp/`.
- **Kernel timeouts:** `libwarp/warp_tt.c` `TimerTimeout()` and `TimerTimeout_r()` keep the sleep form and immediate timeouts on virtual time. Logs: `evidence/coverage-2/TimerTimeout-green.txt` and its red.
- **Read-only clock page and timer events:** `shm_create_handle` in warpd's `on_hello()`, `shm_open_handle` and a `PROT_READ` `mmap` in `libwarp/warp_core.c`, `MsgRegisterEvent` in `libwarp/warp_timer.c` `timer_create()` and `MsgDeliverEvent` in `release_one()`. Logs: `evidence/coverage/`.
- **Library interposition:** `engine/warp-run/warp-run.c` `main()` sets `LD_PRELOAD` to `libwarp.so` and caps threads with `RLIMIT_NTHR`. Logs: `evidence/counted-3/`.
- **Ability drop:** `engine/warp-run/warp-run.c` `drop_abilities()` (`procmgr_ability`, denied and locked through exec). Logs: `evidence/ability/`.
- **SLM, priorities, runmasks, watchdog and io-sock:** `config/slm/longnight.xml`, `ThreadCtl(_NTO_TCTL_RUNMASK)` in the `main()` of `warpd`, `lnwatch` and `lnbridge`, `engine/lnwatch/main.cpp` `arm_pulse_timer()` (a private channel and `SIGEV_PULSE_INIT`, read with `MsgReceivePulse`) and `engine/lnbridge/main.cpp` `main()`. Logs: `evidence/bench/`, `evidence/twin-bench/`, `evidence/bench-faults/`.
- **slog2:** `engine/include/ln_slog.h` `ln_slog_open()` (`slog2_register`) and `ln_slog()`, called by warpd and lnwatch. Log: `evidence/twin-bench/twin-fkey-20261211T195712Z/slog2.txt`.
- **The F key:** `engine/warpctl/warpctl.c` sends `DCMD_WARP_SWAP` to `/dev/warp`; warpd's `on_swap()` takes it only from root outside the aged group. Logs: `evidence/twin-bench/twin-fkey-20261211T195712Z/fkey.json`, and the red `evidence/twin-bench/twin-nofkey-20261211T192416Z/`.
- **Boot image:** `tools/build_ifs_ln.py` (`mkifs`), `config/ifs/`, and `engine/longnight/main.cpp` `check_image()`, `check_wait()`, `check_threads()`. Logs: `evidence/boot/`.
- **Codelab:** `docs/codelab/keep-a-qnx-service-alive-with-slm.md`, with its source in `docs/codelab/src/` and its recorded dry run in `docs/codelab/DRYRUN.md`.

## Twin panel

The site's `/panel` opens on a replay of a recorded twin bench from the QNX guest, and calls no local address. To run the site yourself, run `npm --prefix web/site ci`, then `npm --prefix web/site run dev`, and open `/panel` on the local site. A page served from this machine tries a live bridge first and falls back to the replay.

- Mock. From the repo root, run `python3 -I host/mock_lnbridge.py`.
  The panel labels that run REPLAY, REFERENCE MODEL, not a QNX run.
- Guest. Start `lnbridge` on guest port 8080 when it is available. Forward
  that port to Mac port 8091 in QEMU. The panel connects to
  `http://127.0.0.1:8091` by default.

See the [panel protocol](docs/PANEL-PROTOCOL.md).

## Build and run

- **QNX version:** QNX 8.0. We build with QNX SDP 8.0 (free with a QNX Everywhere licence). In the quickstart guest, `uname` reports `QNX qnxqemu 8.0.0 2026/06/05-16:26:03EDT x86pc x86_64`. Our own boot image reports the SDP kernel's build date, 2026/10/30, because `mkifs` links the SDP's kernel.
- **Target:** QEMU, x86_64. The QNX 8.0 x86_64 quickstart guest from the SDP boots in `qemu-system-x86_64` under TCG with 4 vCPUs and 4 GB on a Mac, with a copy-on-write disk overlay. It has not been run on hardware. Counted log headers record the QEMU executable name and arguments (`qemu_cmd`). Later lanes used more guests made the same way; each lane note in `docs/lanes/` names its guest.
- **Toolchain:** the SDP's `gcc_ntox86_64` toolchain, always with `-D_QNX_SOURCE`:
  - `qcc -Vgcc_ntox86_64 -std=c11` for `libwarp`, `ventd`, `warp-run` and the on-target tests (`libwarp/Makefile`, `ventd/Makefile`, `engine/Makefile`, `tests/guest/Makefile`).
  - `q++ -Vgcc_ntox86_64_cxx -std=c++20` for `warpd`, `lnwatch` and `lnbridge` (`engine/Makefile`).
  - Host: Python 3.11 or later for the verifiers (checked on 3.11, 3.12 and 3.14; 3.9 fails), the forecast and the guest driver, and Node 22.13 or later in the 22.x series, or Node 24 or later, for the site and panel.

QNX SDP 8.0 has Linux and Windows host tools only. Create a Linux x86_64 Docker container named `qnx-dev` with QNX SDP 8.0 installed at `~/qnx800` for its build user; `engine/build.py` builds there. Nothing from the SDP, no QNX binary and no image is in this repo (QNX licence).

1. Host checks (no QNX needed). Run them in a full `git clone` of this repository, not a ZIP download or a shallow clone: 4 host tests call git and fail without a repository, and the counted-mp, coreMQTT and PREREG checks read the git history. The first command runs the host tests; the others re-check the committed evidence, as CI does:

   ```sh
   python3 -m unittest discover -s tests/host -v
   python3 -B -I tools/verify_evidence.py --counted --runs evidence/counted-3/runs.json evidence/counted-3/*/*.jsonl
   python3 -B -I tools/verify_evidence.py --counted-mp evidence/counted-mp/runs.json
   python3 -B -I tools/verify_evidence.py --forecast evidence/forecast-on-target/runs.json
   python3 -B -I tools/verify_evidence.py --coverage docs/coverage.json
   python3 -B -I tools/verify_realprog.py
   python3 -B -I tools/verify_evidence.py --prereg
   ```

2. Build for QNX. `engine/build.py` copies the committed sources into the `qnx-dev` container, runs `make` there with the SDP for `engine`, `libwarp`, `ventd`, `tests/guest` and `realprog/coremqtt`, and copies `build-qnx/` back:

   ```sh
   python3 -I engine/build.py
   ```

3. Boot the guest from a folder that holds the quickstart disk as a copy-on-write `overlay.qcow2`, with the quickstart `ifs.bin` one level up. The counted logs record this executable name and these arguments (`qemu_cmd`):

   ```sh
   qemu-system-x86_64 -smp 4 -cpu max -m 4G -drive file=overlay.qcow2,if=ide,id=drv0 -netdev user,id=net0,hostfwd=tcp:127.0.0.1:2223-:22,hostfwd=tcp:127.0.0.1:8091-:8080 -device virtio-net-pci,netdev=net0,mac=52:54:00:cf:bf:02 -object rng-random,filename=/dev/urandom,id=rng0 -device virtio-rng-pci,rng=rng0 -kernel ../ifs.bin -chardev socket,id=ser0,path=serial.sock,server=on,wait=off,logfile=serial-boot.log,logappend=off -serial chardev:ser0 -monitor unix:monitor.sock,server=on,wait=off -display none -daemonize -pidfile qemu.pid
   ```

   To boot our own image instead, build it with `python3 -I tools/build_ifs_ln.py --out <guest folder>/ifs-ln.bin` and pass that file to `-kernel`; then `python3 -I tests/guest/boot_check.py --expect pass --image <guest folder>/ifs-ln.bin` records `longnight check`.

4. Run on the guest. Put `QNX_GUEST_SOCK` (the path of `serial.sock`) and the guest login in `.private/guest.env` (gitignored), then:

   ```sh
   python3 -I engine/run_counted.py --smoke      # a trial set, written to .private/smoke/, never counted
   python3 -I engine/run_counted.py --forecast --out "evidence/forecast-recheck-$(date -u +%Y%m%dT%H%M%SZ)"   # the forecast seeds again, in a new folder
   python3 -I tests/guest/bench.py --trial       # the twin bench under SLM, written to .private/bench-trial/, bridge on 127.0.0.1:8091
   ```

   The lane notes in `docs/lanes/` list the commands for the other runs (`engine/run_mp_counted.py`, `realprog/run_real.py`, `tests/guest/planted_mp.py`, `tests/guest/ability.py`, `tests/guest/coverage.py`).

The SLM codelab has its own build and dry-run steps in `docs/codelab/DRYRUN.md`.

Licence: Apache-2.0. QNX is a trademark of BlackBerry Limited. coreMQTT is MIT-licensed; its LICENSE files are kept with the pinned source in `realprog/coremqtt/`.
