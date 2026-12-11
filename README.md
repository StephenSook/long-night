# Long Night

**Judges:** start with [JUDGES.md](JUDGES.md), three minutes with no QNX setup.

Engineers who keep ventilators running can watch a ventilator-style program live months in a QNX guest and see the virtual day it breaks, while a real-time copy keeps going. The engine runs our own single-threaded test program, `ventd`, and supports only the calls marked COVERED in `docs/coverage.json`. The demonstration uses planted faults in a ventilator-style test program, `ventd`, which is not a medical device.

Built on QNX 8.0. A development and test tool, prototype, not for real-world use: it runs on QNX in QEMU on a Mac. The real long soak still runs for sign-off.

What runs today, with committed logs: `warpd`, a QNX resource manager, gives an unmodified program a virtual clock through `libwarp.so` (loaded with `LD_PRELOAD`). In counted runs, warpd moves the clock to the next virtual deadline only after the kernel reports that the program's single thread is in a wait warpd accepts. Runs with several processes are development trials. Our demo service `ventd` (ventilator-style, with planted defects, not a medical device) fails on virtual day 170.666667 with its alarm-table defect and on day 248.551389 with its counter-wrap defect, and runs 3,652 days clean with both fixed. Each case gave the same result and the same normalized event hash in 5 of 5 runs (`evidence/counted-3/`, checked by `tools/verify_evidence.py --counted`; the earlier set `evidence/counted-2/` predates the launch guards and is kept as history). On the guest, the bench (`tests/guest/bench.py`) runs a real-time copy and an aged copy of the same `ventd` file side by side under our own SLM configuration, with a watchdog on a private pulse timer and `lnbridge`, a read-only event stream for the panel. Both copies run the same `ventd` file with different wake periods: the real-time copy uses `--period-ms 100` and the aged copy `--period-ms 60000` (`config/bench/start-rt.sh:10`, `config/bench/start-aged.sh:12`). In the recorded bench, when the aged copy failed on its virtual day 170.666667, SLM restarted `warpd-aged` and the aged `ventd` that depends on it; the real-time `ventd` kept its PID and reported zero restarts (`evidence/bench/`). The bench is a development run and is never counted. It stops its last aged run when it ends; that run is marked STOPPED BY BENCH in the bench's `teardown.txt` and `runs.json`, and its NO_FAILURE footer is not a result. The panel (`/panel` on the site, `web/site/`) draws that stream. The LN-T1 evidence folder (`evidence/film/`) records the live guest bridge's fault, stop and restart frames. `docs/QNX-MAP.md` says which QNX features are wired and links each one's log.

Work in progress for the QNX Global Hackathon (December 2026). See `docs/PREREG.md` for the pass rules written before any counted run.

## Where QNX lives

Each line names the code and a log of it running on the QNX 8.0 guest. `docs/QNX-MAP.md` has the full table, with the status of every row.

- **Message passing, deferred reply:** `libwarp/warp_core.c` `warp_park()` sends `devctl(DCMD_WARP_PARK)` to `/dev/warp`. `engine/warpd/main.cpp` `on_park()` returns `_RESMGR_NOREPLY`, so the caller stays blocked, and `release_one()` and `reply_park()` answer with `MsgReply` when its queued deadline is due. Logs: `evidence/counted-3/` (the `ventd` events that result).
- **Resource manager `/dev/warp`:** `engine/warpd/main.cpp` `main()` (`resmgr_attach`), `on_read()`, `on_write()` and `on_devctl()`. Log: `evidence/planted/planted-warp-lost-20261211T023923Z.devwarp.txt`.
- **Channel flags:** warpd's `main()` creates its channel with `_NTO_CHF_FIXED_PRIORITY`, `_NTO_CHF_UNBLOCK` and `_NTO_CHF_DISCONNECT` (`on_unblock()`, `on_close_ocb()`). A supported operation that detects clock-server loss can report WARP LOST and exit (`libwarp/warp_core.c` `warp_lost()`). Log: `evidence/planted/planted-warp-lost-20261211T023923Z.jsonl`.
- **Thread state from the kernel:** `devctl(DCMD_PROC_TIDSTATUS)` in `tid_status()`, read by `group_quiet()` and `thread_quiet()`, so the clock moves only after the kernel reports a wait warpd accepts (counted runs have one process with one thread). Logs: `evidence/planted/planted-timed-reply-20261211T023048Z.jsonl`, `evidence/serial/boot-to-verdict-20261211T035023Z.log`.
- **Read-only clock page and timer events:** `shm_create_handle` in warpd's `on_hello()`, `shm_open_handle` and a `PROT_READ` `mmap` in `libwarp/warp_core.c`, `MsgRegisterEvent` in `libwarp/warp_timer.c` `timer_create()` and `MsgDeliverEvent` in `release_one()`. Logs: `evidence/coverage/`.
- **Library interposition:** `engine/warp-run/warp-run.c` `main()` sets `LD_PRELOAD` to `libwarp.so` and caps threads with `RLIMIT_NTHR`. Logs: `evidence/counted-3/`.
- **SLM, priorities, runmasks, watchdog and io-sock:** `config/slm/longnight.xml`, `ThreadCtl(_NTO_TCTL_RUNMASK)` in the `main()` of `warpd`, `lnwatch` and `lnbridge`, `engine/lnwatch/main.cpp` `arm_pulse_timer()` (a private channel and `SIGEV_PULSE_INIT`, read with `MsgReceivePulse`) and `engine/lnbridge/main.cpp` `main()`. Logs: `evidence/bench/`.
- **Codelab:** `docs/codelab/keep-a-qnx-service-alive-with-slm.md`, with its source in `docs/codelab/src/` and its recorded dry run in `docs/codelab/DRYRUN.md`.

## Twin panel

Run `npm --prefix web/site ci`, then `npm --prefix web/site run dev`.
Open `/panel` on the local site.

- Mock. From the repo root, run `python3 -I host/mock_lnbridge.py`.
  The panel labels the reference-model run REPLAY.
- Guest. Start `lnbridge` on guest port 8080 when it is available. Forward
  that port to Mac port 8091 in QEMU. The panel connects to
  `http://127.0.0.1:8091` by default.

See the [panel protocol](docs/PANEL-PROTOCOL.md).

## Build and run

- **QNX version:** QNX 8.0. We build with QNX SDP 8.0 (free with a QNX Everywhere licence). In the guest, `uname` reports `QNX qnxqemu 8.0.0 2026/06/05-16:26:03EDT x86pc x86_64`.
- **Target:** QEMU, x86_64. The QNX 8.0 x86_64 quickstart guest from the SDP boots in `qemu-system-x86_64` under TCG with 4 vCPUs and 4 GB on a Mac, with a copy-on-write disk overlay. It has not been run on hardware. Counted log headers record the QEMU executable name and arguments (`qemu_cmd`).
- **Toolchain:** the SDP's `gcc_ntox86_64` toolchain, always with `-D_QNX_SOURCE`:
  - `qcc -Vgcc_ntox86_64 -std=c11` for `libwarp`, `ventd`, `warp-run` and the on-target tests (`libwarp/Makefile`, `ventd/Makefile`, `engine/Makefile`, `tests/guest/Makefile`).
  - `q++ -Vgcc_ntox86_64_cxx -std=c++20` for `warpd`, `lnwatch` and `lnbridge` (`engine/Makefile`).
  - Host: Python 3 for the verifier, the forecast and the guest driver, and Node 22.13 or later in the 22.x series, or Node 24 or later, for the site and panel.

QNX SDP 8.0 has Linux and Windows host tools only. Create a Linux x86_64 Docker container named `qnx-dev` with QNX SDP 8.0 installed at `~/qnx800` for its build user; `engine/build.py` builds there. Nothing from the SDP, no QNX binary and no image is in this repo (QNX licence).

1. Host checks (no QNX needed). Run them in a `git clone` of this repository, not a ZIP download: 4 host tests call git and fail without a repository. The second command re-checks the published counted runs from their logs, and the fourth the on-target forecast runs:

   ```sh
   python3 -m unittest discover -s tests/host -v
   python3 -B tools/verify_evidence.py --counted --runs evidence/counted-3/runs.json evidence/counted-3/*/*.jsonl
   python3 -B tools/verify_evidence.py --prereg
   python3 -B tools/verify_evidence.py --forecast evidence/forecast-on-target/runs.json
   ```

2. Build for QNX. `engine/build.py` copies the committed sources into the `qnx-dev` container, runs `make` there with the SDP for `engine`, `libwarp`, `ventd` and `tests/guest`, and copies `build-qnx/` back:

   ```sh
   python3 -I engine/build.py
   ```

3. Boot the guest from a folder that holds the quickstart disk as a copy-on-write `overlay.qcow2`, with the quickstart `ifs.bin` one level up. The counted logs record this executable name and these arguments (`qemu_cmd`):

   ```sh
   qemu-system-x86_64 -smp 4 -cpu max -m 4G -drive file=overlay.qcow2,if=ide,id=drv0 -netdev user,id=net0,hostfwd=tcp:127.0.0.1:2223-:22,hostfwd=tcp:127.0.0.1:8091-:8080 -device virtio-net-pci,netdev=net0,mac=52:54:00:cf:bf:02 -object rng-random,filename=/dev/urandom,id=rng0 -device virtio-rng-pci,rng=rng0 -kernel ../ifs.bin -chardev socket,id=ser0,path=serial.sock,server=on,wait=off,logfile=serial-boot.log,logappend=off -serial chardev:ser0 -monitor unix:monitor.sock,server=on,wait=off -display none -daemonize -pidfile qemu.pid
   ```

4. Run on the guest. Put `QNX_GUEST_SOCK` (the path of `serial.sock`) and the guest login in `.private/guest.env` (gitignored), then:

   ```sh
   python3 -I engine/run_counted.py --smoke      # a trial set, written to .private/smoke/, never counted
   python3 -I engine/run_counted.py --forecast --out "evidence/forecast-recheck-$(date -u +%Y%m%dT%H%M%SZ)"   # the forecast seeds again, in a new folder
   python3 -I tests/guest/bench.py --trial       # the twin bench under SLM, written to .private/bench-trial/, bridge on 127.0.0.1:8091
   ```

The SLM codelab has its own build and dry-run steps in `docs/codelab/DRYRUN.md`.

Licence: Apache-2.0. QNX is a trademark of BlackBerry Limited.
