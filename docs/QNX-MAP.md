# Where QNX lives in Long Night

This map lists each QNX 8.0 feature Long Night uses, the file and function that will hold it, and what an engineer sees because of it.

- Target: QNX 8.0 (x86_64) in QEMU on a Mac. A development and test tool, prototype, not for real-world use.
- Status words:
  - PLANNED: not built yet. File and function names are the planned names and can change.
  - WIRED: built, the code is in the repo, and a committed log in `evidence/` shows it ran. The row then links the commit and the log.
  - CUT: dropped. The row says why.
- A row moves to WIRED only with its commit link and its evidence log.

## Map

| QNX feature | Planned file and function | What the engineer sees | Status | Commit and log |
|---|---|---|---|---|
| Message passing: a timed wait becomes a message (`MsgSend` parked at the server, `MsgReply` in deadline order) | `libwarp/warp_sleep.c` sleep wrappers; `src/warpd/main.cpp` `on_wait()`, `release_next()` | Months pass for the program under test, and its events happen in the same order on every run | PLANNED | |
| Event delivery for timers (`MsgRegisterEvent`, `MsgDeliverEvent`) | `libwarp/warp_timer.c` `timer_create()` wrapper; `src/warpd/main.cpp` `fire_timer()` | The program's timers fire on the virtual clock | PLANNED | |
| Clock reads from a read-only clock page | `libwarp/warp_clock.c` `clock_gettime()` wrapper; `src/warpd/main.cpp` `publish_clock()` | The program reads the virtual date. Trying to set the clock is refused with `EPERM` | PLANNED | |
| Resource manager `/dev/warp` (`resmgr_attach`, `iofunc_*`) | `src/warpd/main.cpp` `attach_dev_warp()` | `cat /dev/warp` shows the current virtual instant | PLANNED | |
| Channel flags: fixed priority, disconnect, unblock | `src/warpd/main.cpp` `make_channel()` | If the clock server stops, the program under test prints WARP LOST and the run is marked VOID. It never falls back to real time | PLANNED | |
| Thread state from the kernel (`devctl` with `DCMD_PROC_TIDSTATUS`) | `src/warpd/quiesce.cpp` `all_blocked()` | Time only jumps when every thread of the program is waiting | PLANNED | |
| Real-time priorities and CPU runmask | `src/common/priorities.h`; `src/warp-run/main.cpp` `set_runmask()`; reasons in `docs/adr/0001-priorities.md` | The watchdog and the real-time copy keep real time while the aged copy runs on the virtual clock. The priorities match `pidin` | PLANNED | |
| Watchdog with a private pulse timer | `src/watchdog/main.cpp` `arm_pulse_timer()` | A WATCHDOG DOWN banner if it stops; otherwise its own miss count | PLANNED | |
| Separate processes: two copies of the same program | `src/ventd/` built once and started twice (real-time copy and aged copy) | Two breath lines. The aged one stops on its failure day; the real-time one keeps going | PLANNED | |
| SLM restart of one component | `config/slm/longnight.xml` | Only the aged copy restarts. The real-time copy never restarts, and both run the same file | PLANNED | |
| Boot image (`mkifs` buildfile) | `config/ifs/longnight.build` | A cold boot brings up the clock server, the watchdog and both copies | PLANNED | |
| Ability drop (`procmgr_ability`) for the aged group | `src/warp-run/main.cpp` `drop_abilities()` | Nothing from outside can reach into the aged copy; a refused action is logged as `EPERM` | PLANNED | |
| Library interposition (`LD_PRELOAD` of `libwarp.so`) | `src/warp-run/main.cpp` `launch()` | The program is not rebuilt for Long Night. Known limits (static binaries, inline cycle-counter reads, waits with no public wrapper) are listed in `docs/coverage.json` | PLANNED | |
| slog2 logging | `src/warpd/main.cpp` `init_log()` | Log lines keep real timestamps beside the virtual date, readable with `slog2info` | PLANNED | |
| io-sock: event stream to the panel | `src/bridge/main.cpp` `serve_events()` | The panel draws both breath lines live, with the guest date in frame | PLANNED | |
