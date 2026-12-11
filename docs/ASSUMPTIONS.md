# Assumptions: day-one probe results

Date: 2026-12-10. Probes P1 to P10 from `docs/PREREG.md`, run before any counted run. Probe P11 was added on 2026-12-11, before the multi-process counted runs; its outputs are committed in `evidence/hold-probe/`.
Platform: the QNX 8.0.5 x86_64 quickstart image in QEMU (TCG, 4 vCPU, 4 GB) on a Mac, driven with `tools/guest.py`. Probe sources: `probes/`. Raw outputs of P1 to P10 stay in `.private/probes/` (not committed).

These are developer notes from the quickstart guest. The probe source is in `probes/`. Exact probe results rely on private transcripts, so each line below reports what the private probe notes record. Use the linked coverage, bench and reader logs for the results that can be checked from this repository. None of this is a timing or performance claim about QNX components (QNX licence 4.6(i)); the per-wake cost from P9 is kept private.

## Summary

| Probe | Verdict | What the private probe notes record |
|---|---|---|
| P1 image identity | PASS (recorded) | `uname -a` reports QNX 8.0.0 kernel build 2026/06/05, image build date 2026-09-02, kernel `procnto-smp-instr`; programs launched from the shell load `/usr/lib/libc.so.6` |
| P2 symbol diff | PASS | 0 missing: every undefined dynamic symbol of every probe binary is exported by the guest's own libraries |
| P3 interposition reach | PASS, with named escapes | The probe exercised selected application and library call paths, and the wrappers fired for each call listed under P3, including calls libc and libc++ make internally. Inline `ClockCycles()` bypassed preload |
| P4 thread state reads | PASS (same uid or root) | `DCMD_PROC_TIDSTATUS` shows REPLY with the server's pid and chid, NANOSLEEP and SEM with the timeout-active bit, CONDVAR without it; in the sampled threads, `sutime` changed for busy threads and stayed unchanged for blocked threads; `DCMD_PROC_TIMERS` lists armed timers |
| P5 event delivery | PASS | a registered pulse is delivered; an unregistered one fails with `EACCES` (also as root) |
| P6 fixed-priority channel under resmgr | PASS (root) | resmgr on a channel made with `_NTO_CHF_FIXED_PRIORITY` keeps its own priority for clients at four other priorities; the control channel without the flag takes each client's priority |
| P7 runmask | PASS | `ThreadCtl(_NTO_TCTL_RUNMASK, 0x8)` returns 0 as qnxuser and as root; `pidin rmasks` shows `Runmask : 0x00000008` and every sample reports last CPU 3 |
| P8 SLM | PASS (root) | a second `slm -n /dev/slm_probe` with our own one-component config restarted the component after we killed it; the system slm was not touched |
| P9 per-wake cost | RUN, result private | numbers in `.private/probes/P9.md` only; this probe does not trigger the time-lapse label |
| P10 log timestamps and read-only page | PASS | a slog2 line from a preloaded program carries real wall-clock time; `shm_create_handle(..., O_RDONLY, ...)` gives one client a read-only mapping that sees updates |
| P11 stop a member and read it as one snapshot | PASS (root), committed | `DCMD_PROC_STOP` stops every thread before it returns; held blocked threads keep their state and timeout flag; a held thread that is woken stops reading as blocked and does not run until `DCMD_PROC_RUN`; only one write handle at a time; with `_DEBUG_FLAG_RLC` closing it lets the process run. Outputs in `evidence/hold-probe/` |

PREREG gate: the original design used **rung 0** (multi-process, kernel-reported quiescence). P9 is recorded as RUN, not PASS. The counted `ventd` runs (`evidence/counted-3/`) use one member and one thread. The multi-process counted runs (`evidence/counted-mp/`) use `warpd --hold` (P11), under their own dated PREREG section, "2026-12-11: counted runs with several processes and threads".

## P1 image identity
- `uname -a`: `QNX qnxqemu 8.0.0 2026/06/05-16:26:03EDT x86pc x86_64`. `/proc/boot/build.date`: `2026-09-02T18:29:54-04:00`. `/etc/qnx800_welcome_msg.txt`: "Welcome to QNX 8.0 Non-Commercial!". Nothing on the image names 8.0.5 or 805r1; that label comes from the download, and the kernel reports release 8.0.0.
- Two copies of libc exist with the same BuildID `1607a2e1141bd8b7393932756daab012`: `/usr/lib/libc.so.6` (sha256 `45462065828552373a22cbbe31bb2909c8b79358c19c82386224ba6e35ff97b0`) and the boot-image copy `/proc/boot/libc.so.6` (sha256 `b2523878344e0a52c6f4cbf22d1ac24b7576bdb635d91799186000a3027a0ec3`, section headers stripped). Both export the same dynamic symbols.
- A program started from the qnxuser shell resolves libc, libc++, libm and libgcc_s from `/usr/lib` (`LD_LIBRARY_PATH` lists `/usr/lib` before `/proc/boot`).
- The image has no `date` command; scripts use `python3` for wall-clock time.

## P2 symbol diff
- Binaries are built with the SDP at the 8.0.6 build level and run on the 8.0.5 image. Every undefined dynamic symbol of the q++ PIE `p3_calls` (and of the other nine probe binaries) is exported by the guest's own `libc.so.6`, `libc++.so.2`, `libm.so.3`, `libgcc_s.so.1` or `libslog2.so.1`. Missing: none.
- The PIE imports these names directly: `clock_gettime`, `clock_gettime_mon_ns`, `clock_nanosleep`, `nanosleep`, `timer_create`, `timer_settime`, `sem_timedwait`, `sem_clockwait`, `pthread_cond_timedwait`, `pthread_cond_clockwait`, `pthread_mutex_timedlock`, `poll`, `select`, `sigtimedwait`, `sleep`, `usleep`, `time`, `gettimeofday`, `TimerTimeout`, `ClockTime`, `MsgRegisterEvent`, `MsgDeliverEvent`, `dispatch_create_channel`. C++ chrono and thread calls are imported from libc++ (for example `std::__1::chrono::steady_clock::now()`).
- `ClockCycles` is not imported: on x86_64 it is a `static __inline` `rdtsc` in `<x86_64/neutrino.h>`.
- Every libc symbol the SDP's libc exports is also exported by the guest libc. Checked with the SDP's `ntox86_64-nm` and with a stdlib reader of the ELF dynamic segment (kept in `.private/`), which agree.
- Cross-check: `tools/symdiff.py` also reports 0 missing for `p3_calls` against the guest's `/usr/lib` copies, and reports missing symbols when libc is left out (negative control). It cannot read the boot-image copy `/proc/boot/libc.so.6` ("expected exactly one .dynsym section") because that copy has no section headers.

## P3 interposition reach (most important)
Run as qnxuser with `LD_PRELOAD=libp3count.so`. The program's own results were identical with and without the preload. Which wrappers fired for each call (calls made inside libc and libc++ show up because they also go through the dynamic symbol table):

| Call made by the program | Wrappers that fired |
|---|---|
| `clock_gettime` (MONOTONIC, REALTIME) | `clock_gettime` |
| `time()` | `time` only (it does not call `clock_gettime`) |
| `gettimeofday()` | `gettimeofday` only |
| `clock_gettime_mon_ns()` | `clock_gettime_mon_ns` |
| `ClockTime()` | `ClockTime` |
| `ClockCycles()` | none: inline `rdtsc`, cannot be interposed |
| `nanosleep` | `nanosleep`, `timer_timeout`, `TimerTimeout` |
| `clock_nanosleep` (relative and `TIMER_ABSTIME`) | `clock_nanosleep`, `timer_timeout_r`, `TimerTimeout_r` |
| `usleep` | `usleep`, `nanosleep`, `timer_timeout`, `TimerTimeout` |
| `sleep` | `sleep`, `TimerTimeout` |
| `timer_create`, `timer_settime` | `timer_create` + `TimerCreate`; `timer_settime` + `TimerSettime` |
| `sem_timedwait`, `sem_clockwait` | the call itself, `TimerTimeout`, `SyncSemWait` |
| `pthread_cond_timedwait`, `pthread_cond_clockwait` | the call itself, `TimerTimeout_r`, `SyncCondvarWait_r` |
| `poll` | `poll`, `ClockTime`, `TimerTimeout`, `MsgRegisterEvent` |
| `select` | `select`, `pselect`, `ClockTime`, `TimerTimeout` |
| `sigtimedwait` | `sigtimedwait`, `TimerTimeout` |
| raw `TimerTimeout` then `MsgReceive` | `TimerTimeout` |
| `MsgRegisterEvent`, `MsgDeliverEvent` | the call itself |
| `std::chrono::steady_clock::now()`, `system_clock::now()` | `clock_gettime` (libc++ calls it) |
| `std::this_thread::sleep_for`, `sleep_until` | `nanosleep`, `timer_timeout`, `TimerTimeout` (plus `clock_gettime` for `sleep_until`) |
| `std::condition_variable::wait_for` | `clock_gettime`, `pthread_cond_clockwait`, `TimerTimeout_r`, `SyncCondvarWait_r` |
| `std::condition_variable::wait_until` (system clock) | `clock_gettime`, `pthread_cond_timedwait`, `TimerTimeout_r`, `SyncCondvarWait_r` |
| `std::timed_mutex::try_lock_for` | `clock_gettime`, `pthread_cond_clockwait`, `TimerTimeout_r`, `SyncCondvarWait_r` |

What this means for libwarp:
- The tested blocking paths reached `TimerTimeout` or `TimerTimeout_r`, and libc calls them through the dynamic symbol table, so a wrapper can see them.
- libc's own functions call other wrapped functions (`poll` calls `ClockTime`, `TimerTimeout` and `MsgRegisterEvent`). Wrappers at two levels will see each other's calls; libwarp must either replace the outer call completely or wrap only the lowest level, never both forwarding to the real functions.
- An armed `TimerTimeout` applies to the next kernel call only. Our first probe version printed a line between `TimerTimeout` and `MsgReceive`; the write consumed the timeout and `MsgReceive` blocked until the console's Ctrl-C. A wrapper around raw `TimerTimeout` alone cannot know which wait it guards.
- Escapes to list as limits: `ClockCycles()` (inline), and any library that reads time from the system page directly (see P10).

## P4 thread state reads
Target: a qnxuser process whose threads sit in known states. Read with `/proc/<pid>/ctl` (opened `O_RDONLY`) and `devctl`:
- `DCMD_PROC_INFO` and `DCMD_PROC_TIDSTATUS` work as qnxuser on a qnxuser process and as root on any process.
- REPLY-blocked thread: `state=REPLY`, `blocked.connect` gives the server pid, chid, coid and scoid. This is how warpd can tell a member is parked on `/dev/warp`.
- `nanosleep(600 s)`: `state=NANOSLEEP`, `timeout = _NTO_TIMEOUT_ACTIVE | (1 << STATE_NANOSLEEP)`.
- `sem_timedwait`: `state=SEM` with `_NTO_TIMEOUT_ACTIVE | (1 << STATE_SEM)`; `sem_wait`: `state=SEM`, timeout 0.
- `pthread_cond_wait`: `state=CONDVAR`, timeout 0; `pthread_cond_timedwait`: `state=CONDVAR` with `_NTO_TIMEOUT_ACTIVE | (1 << STATE_CONDVAR)`.
- In the sampled threads, `sutime` changed for busy threads and stayed unchanged for blocked threads.
- `DCMD_PROC_TIMERS` lists armed POSIX timers with `_NTO_TI_ACTIVE`, clock id, absolute expiry and interval in the 64-bit `info` field (the `__info32` field is empty).
- Privilege: qnxuser reading a root process can open `/ctl` but not `/as` (`EPERM`). It still sees each thread's state and `blocked.connect`, but `timeout`, `blocked.sync` and `last_cpu` read as zero, and `DCMD_PROC_TIMERS` fails with `EPERM`. Root sees everything. So warpd reads members as root, or members run as warpd's uid.

## P5 event delivery
- Client registers a pulse sigevent with `MsgRegisterEvent(&ev, coid_to_server)`, sends it to the server; the server replies at once and later calls `MsgDeliverEvent(saved_rcvid, &ev)`: rc 0 and the client receives the pulse with the right code and value.
- The same event without `MsgRegisterEvent`: `MsgDeliverEvent` returns -1 with `errno = EACCES` and no pulse arrives. Same result when both processes run as root.

## P6 fixed-priority channel under the resource manager layer
- `ChannelCreate(_NTO_CHF_FIXED_PRIORITY | _NTO_CHF_UNBLOCK | _NTO_CHF_DISCONNECT)` then `dispatch_create_channel(chid, 0)` then `resmgr_attach`. The read handler reports its own priority with `SchedGet`.
- With the flag: clients at priorities 5, 15, 40 and 60 all saw the handler at its own base priority 21.
- Control without the flag: the handler ran at each client's priority, for both current and base priority.
- `resmgr_attach` of a path under `/dev` fails with `EPERM` as qnxuser and works as root.

## P7 runmask
- `ThreadCtl(_NTO_TCTL_RUNMASK, (void *)0x8)` returns 0 as qnxuser and as root.
- `pidin -p <pid> rmasks` shows `Runmask : 0x00000008` (inherit mask unchanged) for that thread only; `last_cpu` from `DCMD_PROC_TIDSTATUS` read 3 in every sample.
- On this guest a runmask of one CPU (0x1, 0x2, 0x4 or 0x8) or of all four (0xf) is accepted and a subset is refused (QNX 8 accepts a mask that matches a configured CPU cluster; other systems can define more): `on -R 0x3` and `on -R 0x7` print "Invalid cluster runmask", and `<SLM:runmask>7</SLM:runmask>` makes SLM fail to start the component with EINVAL (ln guest, 2026-12-11). So the bench pins one program per CPU: lnwatch CPU 0, ventd-rt CPU 1, lnbridge CPU 2, warpd and the aged ventd CPU 3, each confirmed by `pidin` in `evidence/bench/bench-20261211T040838Z/placement.txt`.

## P8 SLM
- The system `slm` (`/proc/boot/slm`, root, config `/proc/boot/slm.cfg`) is running; it has no `/dev/slm` node on this image.
- A second instance `slm -n /dev/slm_probe -V p8.xml` runs as root with our own config. After `kill -9` of the component, slm started it again with a new pid; `slmctl -n /dev/slm_probe listall` lists it. Stopping our slm also stopped its component; nothing was left running.
- As qnxuser the second slm fails: `slm_resmgr_init: unable to register server: Operation not permitted`.
- `slm -n NODE cfg` puts itself in the background and returns once its node exists, so `$!` is not its pid; find it with `pidin arg` as root. As qnxuser `pidin` lists only qnxuser's own processes.
- A component with `<SLM:repair>none</SLM:repair>` that depends on another is restarted with it only while it is still running when the prerequisite restarts. One that has already exited stays stopped. Seen with the default dependency and with `state="session"` (ln guest, 2026-12-11). The bench's ventd-aged script therefore stays up after ventd exits, so warpd-aged's restart brings it back.
- `<SLM:waitfor>` takes the kind as its attribute and the path as its text: `<SLM:waitfor wait="pathname">/dev/warp</SLM:waitfor>`. A path in the attribute fails with "Invalid waitfor/wait attribute". `<SLM:priority>45f</SLM:priority>` gives FIFO 45, kept through `exec` (`pidin`).

## P9 per-wake cost
- Measured with `probes/p9_pingpong.c` (two processes, `MsgSend` and an immediate `MsgReply`). The numbers are timing of QNX components and stay in `.private/probes/P9.md`.
- This probe does not trigger the time-lapse label. The runner stores whole-run host elapsed time privately (`.private/timing/`).

## P10 log timestamps and a read-only shared page
- A program preloaded with the P3 library, set to shift its clock reads by 100 days, saw a `CLOCK_REALTIME` in March 2027. Its `slog2f` line, read back with `slog2info -f`, carried the real time (between the real times read just before and just after), and `slog2f` made no call to any wrapped function. `libslog2` imports `_syspage_time` and no clock function. Log timestamps stay real; virtual time must be written into the message text if a log line needs it.
- `shm_create_handle(fd, client_pid, O_RDONLY, &h, 0)` on a `SHM_ANON` object works as qnxuser. The client's `shm_open_handle(h, O_RDONLY)` and `mmap(PROT_READ)` work and see the server's later writes. Write access is refused three ways: `mmap(PROT_WRITE)` on the handle's fd, `mprotect` to `PROT_WRITE`, and `shm_open_handle` with `O_RDWR` on a read-only handle (all `EACCES`). A handle opens once (a second open gives `ESRCH`) and only in the process it was made for (`ESRCH` from another process).

## P11 stop a member process and read it as one snapshot
Added 2026-12-11 (LN-Q1). Source `probes/p11_hold.c`, run with `sh probes/run_p11.sh 2000`. The prober runs as root and the subject as qnxuser. Unlike P1 to P10, the outputs are committed, as states, counts and yes or no answers only (no durations): `evidence/hold-probe/p11-20261211T183430Z.txt`, `p11-exit-release-20261211T185622Z.txt`, `p11-exit-freeze-20261211T185612Z.txt` and `stuck-at-exit-20261211T183515Z.txt`.
- `DCMD_PROC_STOP` on `/proc/<pid>/ctl` opened for write returns only once every thread of the process has stopped: a busy thread's counter never moved after the stop returned (2000 of 2000 cycles).
- A held thread blocked in REPLY, SEM, CONDVAR or NANOSLEEP keeps that state and its kernel timeout flag.
- A held thread woken by `sem_post` no longer reads as SEM (in each of the 1114 cycles where it was posted while held) and does not run until `DCMD_PROC_RUN`.
- No unblock request reaches the server a held thread waits on, and no blocked call returned early: 0 EINTR and 0 spurious wakes, counted by the subject in the runs where it finished.
- Only one handle may be open for write at a time (a second gets EBUSY).
- With `_DEBUG_FLAG_RLC` set, closing the write handle lets a stopped process run again, also while a read-only handle stays open.
- The write handle makes the holder the process's debugger, and the kernel stops a debugged process at termination until that handle closes. A stop made while procfs can still read the exiting process is released when the handle closes; a stop made after procfs refuses the process (EINVAL) was not released, and that process stayed stopped in its exit. So warpd lets go of a member before it exits (`release_debugger`) and never stops a member that is leaving.
- What this gives warpd: while every member is held, a thread can only go from quiet to not quiet, never back. If every thread reads as quiet after the last member is held, the whole group was quiet together at the moment the last member stopped.

## Allowed as qnxuser vs root

| Action | qnxuser | root |
|---|---|---|
| `LD_PRELOAD` of our library into our own program | yes | not tested |
| `DCMD_PROC_TIDSTATUS` full fields on a same-uid process | yes | yes |
| Same on another uid's process | state and `blocked.connect` only; timeout, sync and CPU zeroed; timers `EPERM` | yes |
| `MsgRegisterEvent` / registered `MsgDeliverEvent` | yes | yes |
| Unregistered `MsgDeliverEvent` | `EACCES` | `EACCES` |
| `resmgr_attach` under `/dev` | `EPERM` | yes |
| `ThreadCtl(_NTO_TCTL_RUNMASK)` | yes | yes |
| Second `slm` instance | `EPERM` | yes |
| `shm_create_handle` read-only handle | yes | not tested |

## Probe mistakes found and fixed (kept so they are not repeated)
- `struct itimerspec` on QNX is laid out `{ it_value, it_interval }`. A positional initializer written for the other order set `it_value` to zero, which disarms the timer without an error. Use designated fields.
- Output between `TimerTimeout` and the call it guards consumes the timeout (see P3).
- A child that leaves with `_exit()` loses buffered `printf` output when stdout is a file; set stdout unbuffered in forking probes.

## Engine limits (what warpd is built to do, and where it stops)
- **Two kinds of counted runs.** The counted `ventd` runs are single-member, single-thread, without `--hold`. The multi-process counted runs use `--hold` (below). In both, the quiescence check is a check, not a proof: a real wait can still end between scans.
- **Counted `ventd` runs are single-member, single-thread.** Without `--hold`, the quiescence check is built for single-thread, single-member groups only. Counted `ventd` runs enforce that shape four ways: warpd admits exactly one process (`--admit-only`), `warp-run --one-thread` sets that process's thread limit to 1 (`RLIMIT_NTHR`), the runner refuses a run whose log has member events from any slot but 0 or any thread but the first, and the verifier refuses the same in `--counted` mode. Without `--hold`, groups with more members or threads are for development only and are never counted. The counted runs in `evidence/counted-3/` (code `3b3932f`) were launched this way, and their format 3 receipts record the exact warpd and warp-run arguments; `evidence/counted-2/` (code `1677129`) predates `--admit-only`, `--one-thread` and the reader self-test, and is kept as history. The pingpong test (`tests/guest/planted_fixes.py pingpong`) showed that in a group of several members, one member can wake another through a shared semaphore, condvar, mutex or queue after the scan read it as blocked. Without `--hold`, with several members, warpd counts a thread as quiet only when it is parked on warpd or has exited. A several-member group whose member waits on another member, or on a virtual timer's signal instead of a park, therefore never goes quiet and does not finish without `--hold`. In the first pingpong evidence on that rule (`e5126b1`), 2 of 5 development runs were VOID with an `uncovered` wait logged near member exit; the 5 committed later runs on the same rule (evidence at `7c387ab`, commit `430fce5`) showed none.
- **Why those 2 of 5 runs went VOID (found 2026-12-11, `docs/lanes/ln-q1.md` section 1).** They were members exiting, not waits that escaped libwarp. When a QNX 8.0 process exits, the kernel closes its connections from that process's own thread, and each close is a `MsgSendv` with a SEND and REPLY kernel timeout armed. warpd read that thread state, saw a kernel timeout, and logged an escaped wait. Red: `evidence/planted-q1/planted-exit-members-20261211T183542Z.jsonl`, 600 short-lived members under the warpd before the fix (`88eb10d`, with a stderr diagnostic): 7 `uncovered` waits, all for exiting members, each in REPLY in `MsgSendv` with process flags that carry `_NTO_PF_TERMING`, and the run is VOID. Checked privately: the guest libc's exit path makes no close and no `TimerTimeout` call, so the timed closes come from the kernel's teardown. The fix: `engine/warpd/main.cpp` `member_exiting()` reads a member's process flags before any of its threads, and a member marked terminating is not quiet and its threads are not read; `libwarp/warp_core.c` `warp_bye()` (an `atexit` handler) tells warpd the member is leaving before the teardown starts. Green: `evidence/planted-q1/planted-exit-members-20261211T185645Z.jsonl`, the same 600 members with no `uncovered` wait, and the run is not VOID.
- **Multi-process counted runs use `--hold`.** With `--hold`, warpd stops every member process (`DCMD_PROC_STOP`) before it reads any thread and resumes them after (`DCMD_PROC_RUN`), so each scan is one snapshot of the whole group (P11). In that snapshot a thread blocked on another member (a semaphore, condition variable, mutex, message queue, or a QNX message to another member's channel) counts as quiet; a message to warpd itself or to a server outside the group does not, and a member that is exiting is never stopped and is not quiet. The second-thread VOID rule below applies only without `--hold`. Under the PREREG section "2026-12-11: counted runs with several processes and threads" (commit `f47d935`), 25 runs at code `370457d` are in `evidence/counted-mp/`: two processes (mp-ties), one process with two threads (mp-threads) and two processes passing QNX messages (mp-msg) each logged the expected events with one hash in 5 of 5; one real timed wait (mp-refuse) made the run VOID in 5 of 5; a deadlock (mp-stall) was reported as a stall in 5 of 5. `python3 -B -I tools/verify_evidence.py --counted-mp evidence/counted-mp/runs.json` checks them. Not claimed: a group that a process outside it acts on (an outside post or message can wake a member after the scan); waits libwarp does not wrap are still found by sampling, not prevented; without slot hints (`WARP_MEMBER`), slots follow the order processes say hello, so tie order is fixed only when each process has its own slot, as `engine/guest/run_mp.sh` gives; a member that dies without saying goodbye (a signal, `_exit()`) at the very moment warpd stops it can be left stopped in its exit (P11).
- **Without `--hold`, single-thread members only.** Without `--hold`, warpd reads each thread's state one at a time while the members run. In a group of one member with one thread, the launch guards above (`--admit-only` and `warp-run --one-thread`) stop a second process from joining and a second thread from starting, so no other thread in the group can wake that thread after the scan reads it as blocked. That does not prove that every accepted wait stays quiet until warpd acts. warpd still checks each park for a pending unblock and reads the thread state again at every release attempt, and a real wait can still end between scans (next item). With two threads, a thread read as blocked can be woken by a second thread that then blocks somewhere else before it is read, and the scan would pass while the first thread is runnable. So without `--hold` a member seen with any thread but its first, live or exited and not yet joined, makes the run VOID (an exited thread can have woken the first one just before the scan read it); in logs from LN-Q1 on, the VOID reason ends "without --hold the quiescence check covers single-thread members only". The counted `ventd` runs use single-thread members only (ventd is single-threaded); the multi-process counted runs use `--hold`, where a second thread is allowed (mp-threads). Every scan reads every thread of every member, even after one is found busy, so the count does not depend on which thread was running. A park, timer or log request from any thread but the first also makes the run VOID, and the verifier rejects a counted log with a member event from any thread but the first. `--allow-threads` turns the check off for development runs, which are never counted. A thread that starts, acts and is joined between two reads, without sending warpd a request or logging, leaves no trace for the scan. Counted runs close that gap in the kernel: `run1.sh` starts ventd with `warp-run --one-thread`, which sets the process thread limit (`RLIMIT_NTHR`) to 1 before exec, so `pthread_create` fails with EAGAIN (`tests/guest/planted_fixes.py signalworker`). Development runs without that option keep the gap.
- **An escaped wait voids the run, but it is found by sampling.** Supported clock reads and sleeps use Long Night. If warpd observes a member thread blocked with a real kernel timeout during a scan (a timed call libwarp does not cover, such as a `TimerTimeout` with a future deadline on another kernel call, `pthread_mutex_timedlock` or `sigtimedwait`; `docs/coverage.json` lists these as UNCOVERED), it logs `uncovered` and marks the run VOID. warpd reads the timeout before any state counts as quiet, so a SEND or REPLY wait under `TimerTimeout`, a park on warpd itself included, is caught the same way. The exception is a member the kernel marks as terminating: its own connection closes carry a kernel timeout too, so warpd does not read its threads and waits for it to go (`member_exiting()`, above). warpd looks for such waits at every release attempt and, while members run with nothing parked, at a fixed real-time interval. A timed wait shorter than that interval can finish unseen. ventd's surface check rejects the libc timed waits, so the demo target never makes one.
- **warpd checks its own thread-state reader before every run.** Quiescence rests on reading `procfs_status` correctly on this kernel: the thread state, the pid a REPLY-blocked thread waits on, and the flag for an armed kernel timeout. Before `/dev/warp` exists, warpd blocks three of its own threads in known states (REPLY on a warpd channel, `pthread_cond_wait`, `pthread_cond_timedwait`) and reads each back through the same `devctl(DCMD_PROC_TIDSTATUS)` call every scan uses. Any mismatch makes the run VOID. A counted run needs warpd's "reader self-test passed" line in its output (the counted-3 receipts record it); counted-2 was run before the self-test existed. `tests/guest/planted_fixes.py selftest` shows it passing as built and voiding the run when told to expect the wrong state (`--selftest-fault`, tests only): `evidence/planted/planted-reader-selftest-20261211T034155Z.jsonl` and `evidence/planted/planted-reader-selftest-20261211T034213Z.jsonl`.
- **Only the launched process can join.** `/dev/warp` is open to every guest process for reading the clock, but with `--admit-only PID` warpd accepts a hello only from the processes it names (`--admit-only` may be given once per process; the multi-process counted runs name two, and virtual time does not move until each has joined or died). Counted runs start ventd from a launcher subshell that execs warp-run and then ventd, so ventd keeps the subshell's pid, and pass that pid. Any other process, a child of ventd included, cannot join, park or log. warpd refuses a malformed, zero or negative pid and one that names no live process, and holds the admitted process's procfs handle from startup; the handle follows the process through exec and fails once it has exited, and then admission closes, so a later process given the same pid number cannot join. For counted `ventd` runs the verifier also rejects any event from a member slot other than 0.
- **Counted runs launch only the binaries the runner checked.** Each batch of counted runs gets its own guest folder (`mkdir -m 700`, named for the commit plus a random part); the runner pushes the binaries and `run1.sh` there, pulls the binaries back and hashes them, and writes those hashes to `SUMS` in the folder. Before every launch `run1.sh` hashes each binary again against `SUMS` and stops, with no status line, on any difference; the runner counts a run only with that script's re-hash line for the run's own folder. Other tools write `/tmp/ln`, never a batch folder. What remains: a process running as the same guest user could still write into the batch folder in the moment between the re-hash and the exec. Nothing in Long Night does that.
- **ventd has an opt-in breath page from `36ec565`.** `--breath-shm NAME` writes a sample count, ventd's own elapsed milliseconds and a breath waveform into shared memory after each wake; memory writes only, no log line. The counted runs in `evidence/counted-2/` used the earlier file (ventd SHA-256 `0c4ff7be...`, in their receipts). From `36ec565` the file differs (`53dab1e8...` built at `da3c343`), and again from `cbd6164`, breath page v2 (`ea204094...` built at `780a052`). Run with the counted arguments and no breath page, each logs the same events: `evidence/ventd-breath-check/` holds one table and one wrap run with each file, whose normalized hashes equal counted-2's, checked by `tests/host/test_evidence.py`. Counted runs never pass `--breath-shm`; the bench passes it to both copies.
- **The bench is a development run and is never counted.** `tests/guest/bench.py` runs under SLM with one member: the aged ventd under `warp-run --one-thread`. The benches in `evidence/bench/` started warpd without `--admit-only`; from `e093f70` the twin bench (`evidence/twin-bench/`) starts warpd with `--admit-only`, as counted runs do, and warp-run with `--drop-abilities` too. Its logs say `qemu_cmd: "bench"` and `scenario: "bench-twins"`, and the first aged run of each bench is checked with `tools/verify_evidence.py`. The second aged run is stopped with the bench: SLM's stop ends its ventd, warpd then ends because its only member left, and its footer says NO_FAILURE at whatever virtual day it had reached. That run is not a completed run, and `tools/verify_evidence.py` rejects it as outside the window. In the twin bench with the F key, the second aged run is the fixed build: it reached its 3,652-day horizon and ended on its own. warpd cannot tell a member that was killed from one that exited, so a counted run also checks ventd's exit status (`run_counted.py`). The committed bench evidence keeps only the state frames (hello, twin, fault, watchdog), a list of the other frame kinds that arrived (no counts, no dates) and a snapshot without its date; the full stream stays in `.private/`.
- **Clocks.** Failure days use the test program's virtual clock. Public logs carry wall-clock start metadata: `started_utc`, and run ids that carry a time, which the verifier needs.
