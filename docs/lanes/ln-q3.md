# Lane LN-Q3: QNX depth and the twin product

> Update 2026-12-12 (LN-P5W): two notes below are done. `docs/QNX-MAP.md` shows the boot image, ability drop and slog2 rows as WIRED, and `tools/verify_evidence.py --prereg` passes at `ec9ef57`. The note below is kept as written.

Branch `lane/ln-depth`. Every guest run below ran on guest ln-c (QNX 8.0
x86_64 under QEMU TCG on the Mac, 4 vCPUs) from binaries built by
`engine/build.py` at commit `92eb9bb`, the commit each record names.
After merging main (LN-Q1's warpd with `--hold` and `WARP_BYE`, LN-WEB's
site), the twin bench and the cold-boot check were recorded again at the
merged head `ee1b20e`: `evidence/twin-bench/twin-fkey-20261211T195712Z/`
(39 of 39 checks) and `evidence/boot/boot-pass-20261211T200722Z/`.
Prototype, not for real-world use.

## What is new, in one table

| Item | Status | Where in the code | Green | Red |
| --- | --- | --- | --- | --- |
| 1. Our own boot image and `longnight check` | DONE | `tools/build_ifs_ln.py` `main()`, `boot_config()`, `build_image()`; `config/ifs/`; `engine/longnight/main.cpp` `check_image()`, `check_wait()`, `check_threads()` | `evidence/boot/boot-pass-20261211T191403Z/` | `evidence/boot/boot-warp-missing-20261211T191405Z/` (exit 11), `evidence/boot/boot-not-our-image-20261211T193832Z/` (exit 10) |
| 2. Ability drop for the aged group, with EPERM | DONE | `engine/warp-run/warp-run.c` `drop_abilities()`; `tests/guest/ability_probe.c` | `evidence/ability/ability-20261211T191428Z/green.txt` | same folder, `red.txt` |
| 3. Engine events in slog2 | DONE | `engine/include/ln_slog.h`; `engine/warpd/main.cpp` (`ln_slog_open("warpd")` and its call sites); `engine/lnwatch/main.cpp` `look()` | `evidence/twin-bench/twin-fkey-20261211T191430Z/slog2.txt`; `evidence/boot/boot-pass-20261211T191403Z/result.json` (`slog2`) | the main-branch bench (`evidence/bench/*`) has no slog2 record; see "Red logs" |
| 4. The F key: `warpctl swap-fixed` and `POST /swap-fixed` | DONE | `engine/warpctl/warpctl.c`; `engine/warpd/main.cpp` `on_swap()`; `engine/lnbridge/main.cpp` `start_swap()`, `load_swap_token()`, `same_token()`; `config/bench/start-aged.sh`; `ventd/Makefile` (`ventd-fixed`) | `evidence/twin-bench/twin-fkey-20261211T191430Z/` | `evidence/twin-bench/twin-nofkey-20261211T192416Z/`; four planted refusals in `fkey.json` |
| 5. Live failure card: event hash and forecast | DONE | `engine/lnbridge/main.cpp` `refresh_fault()`, `tick_forecast()`; `engine/lnbridge/ln_forecast.py` | `frames.jsonl` in both twin-bench folders | the main-branch bench frames carry `"receipt_sha256": null` and no forecast (`evidence/bench/*/frames.jsonl`) |
| 6. lnwatch reads the heartbeat rings; SLM repair for lnwatch, lnbridge, ventd-rt | DONE | `engine/lnwatch/main.cpp` `read_page()`, `look()`; `config/slm/longnight.xml` | `evidence/bench-faults/fault-*-green-*/`; `heartbeat.json` in the F-key bench | `evidence/bench-faults/fault-*-red-*/` (repair none) |
| 7. Bench with `--admit-only`; full twin bench recorded | DONE | `config/bench/start-aged.sh`; `tests/guest/bench.py` | `evidence/twin-bench/twin-fkey-20261211T191430Z/` (39 checks) | `twin-nofkey` (31 checks) |

## 1. Our own boot image and `longnight check`

- `python3 -I tools/build_ifs_ln.py --out <guest dir>/ifs-ln.bin` follows Pull
  Over's recipe (`tools/build_ifs_po.py` in that repo): it extracts the QEMU
  quickstart image in the qnx-dev container, rebuilds its buildfile from that
  extraction, adds `config/ifs/slm-ln.xml` to the system SLM config and our 18
  files to `/proc/boot`, runs mkifs, then compares the new image with the
  quickstart entry by entry. Only `slm.cfg` and the kernel may differ.
- At boot the system SLM runs `/proc/boot/ln-boot.sh` once the root file
  system and the network are up. It starts our own SLM instance
  (`/dev/slm_lnboot`) on `/proc/boot/longnight-boot.xml`, generated from
  `config/slm/longnight.xml`: lnwatch, the aged copy with its warpd, the
  real-time copy and lnbridge, all from `/proc/boot`.
- mkifs strips our ELF files and writes each file's place in the image into
  `p_paddr`. So the image is built twice: the first build gives the stripped
  files' hashes (`p_paddr` zeroed) for the manifest `/proc/boot/ln-image.txt`,
  the second carries it, and the builder checks the second image against it.
- `longnight check` (run as root) exits 0 only when all four hold: every file
  in the manifest matches (exit 10 if not, or if there is no manifest);
  `/dev/warp` is up (exit 11); one supported wait works end to end, a private
  warpd from `/proc/boot` admits the check's own pid and answers its park at
  exactly +60 s of virtual time (exit 13); the thread-state self-test reads a
  REPLY-blocked thread and a condvar wait with a kernel timeout back right
  through `DCMD_PROC_TIDSTATUS` (exit 12). A process alarm ends any check
  still running after 120 s with exit 14.
- `tests/guest/boot_check.py` records it. The green record also keeps the boot
  bench's processes with their priorities and runmasks from pidin, `cat
  /dev/warp`, and our own slog2 lines without times. The record is tied to the
  image QEMU booted: its `-kernel` path, the SHA-256 the run script wrote at
  launch, and the manifest written beside the image.
- Note: `uname` on our image shows the SDP's kernel build date (2026/10/30),
  because mkifs links the SDP's kernel (the same as Pull Over's image).
- The boot bench's F key is refused: no swap token is made at boot (see 4).

## 2. Ability drop for the aged group

- `warp-run --drop-abilities` denies and locks, for root and non-root alike, the
  process-manager abilities the aged copy never needs: among them PATHSPACE,
  RLIMIT, CLOCKSET, PRIORITY, FORK, SETUID. SPAWN stays allowed: on QNX 8.0
  exec goes through spawn, and denying it stopped warp-run's own exec
  (EPERM, seen on the guest). The denials need `PROCMGR_AOP_INHERIT_YES`:
  without it the exec'd program started with its abilities back (seen on the
  guest: the drop held in warp-run and not in the probe).
- warp-run checks the effect before exec and refuses to exec otherwise:
  `resmgr_attach` on a probe path must fail with EPERM, and raising its thread
  limit must fail with EPERM. Its one line appears at every aged start in the
  twin bench (`abilities.txt`).
- `tests/guest/ability.py` runs `ability_probe` as root under a fresh warpd that
  admits only it. Allowed: `clock_nanosleep` through warpd wakes at exactly
  +60 s. Denied: `resmgr_attach /dev/warp-impostor` (a second clock
  authority), again after asking `procmgr_ability` to allow PATHSPACE back
  (the call returns EOK and changes nothing: the lock holds), and
  `setrlimit(RLIMIT_NTHR)` to 2. Red (no drop): all three work, probe exit 1.
  Green: all three refused with EPERM, the allowed wait still exact, exit 0.

## 3. Engine events in slog2

- warpd registers buffer set `warpd` and lnwatch `lnwatch`. Lines are states,
  member slots, pids and virtual days only: ready, reader self-test, member
  joined, a refused hello, the member's fail and horizon lines, the swap
  request, the member leaving, the run's end; lnwatch's heartbeat states.
  The virtual day is rounded to six decimals, the same figure the card shows.
- The bench and the boot check keep slog2info's lines without its timestamps
  (`slog2_public()` in `tests/guest/bench.py`); a line of any other shape is
  dropped, never kept with a time in it.
- slogger2 discards a dead process's buffers after a while (seen: run 1's
  warpd buffer was gone by the end of a bench), so the bench reads slog2 right
  after the restart and again at the end and merges the two reads.

## 4. The F key

- `warpctl swap-fixed` opens `/dev/warp` and sends `DCMD_WARP_SWAP`. warpd
  (`on_swap()`) refuses a member of the aged group and any caller that is not
  root, writes `fixed` to its `--next-build` file through a freshly created
  file (never through a link), and logs it to slog2. The request is not an
  event in the run's log, so the run's event hash is unchanged.
- Nothing enters the running aged group. `config/bench/start-aged.sh` reads
  the choice only at the next start and launches `ventd-fixed` (ventd.c built
  with `VENTD_FIXED_BUILD`: both planted defects compiled out) as the one
  process the new warpd admits.
- The choice and the swap token live in a root-only state folder,
  `/root/.ln-<bench folder>` (mode 700); the bench folder in `/tmp` is writable
  by the console user.
- `POST /swap-fixed` on lnbridge runs `warpctl swap-fixed` without blocking the
  stream. It is refused with 403 unless it arrives through the host's forward
  (peer `10.0.2.2`) and carries the bench's secret token in `X-Swap-Token`
  (constant-time compare). Each bench makes a fresh token as root inside the
  guest and pulls it to the Mac's gitignored `.private/` (mode 0600); both
  copies are removed at teardown. A browser `Origin` is taken only from
  `http://127.0.0.1` or `http://localhost`; the public site never sends F.
- Green (`twin-fkey`): F answered 200; warpd recorded it at virtual day
  4.412500, before the fault (also in warpd's own slog2 order); the faulty run
  failed on virtual day 170.666667; SLM restarted the aged copy into
  `ventd-fixed` (its `exe_sha256` differs), which reached its horizon (3,652
  virtual days, NO_FAILURE, exit 0); both runs ENDED on their own.
- Red (`twin-nofkey`): without F the restart runs the faulty build again and
  fails on the same virtual day with the same event hash.
- Planted refusals in `fkey.json`, each 403 with its reason: no token from the
  Mac; a wrong token from the Mac; the right token from inside the guest to
  the bridge's own port (peer rule); no token from inside the guest through
  the host's forward (it passes the peer rule, which is why the token is
  needed). warpctl ran exactly once in the bench.

## 5. The live failure card

- The fault frame is sent first with `receipt_sha256: null`, then again with
  the run's normalized event hash from warpd's result footer. In the twin
  bench that hash is `b7fa115f...` for the faulty run, equal to the five
  counted table runs (`evidence/counted-3`), and the fixed run's footer equals
  the counted fixed runs' hash `357f1ada...`. Each new run's fault goes out,
  even when it reads exactly like the last.
- `forecast_interval`: once a run's log passes virtual day 20 with no fault,
  lnbridge runs `ln_forecast.py`, which calls `host/forecast.py`'s own
  `forecast()` on that run's samples up to day 20 (python3 on the guest, at
  priority 10). The interval goes on the card only if the helper finished and
  the log, read to a whole record, still had no fail line. On the bench's
  ward-quiet scenario the alarm table fills one slot an hour, so the interval
  is `[170.666667, 170.666667]` (width zero); the helper gives exactly the
  committed on-target forecast for seed 20000 (`tests/host/test_ln_forecast.py`).
  Labelled uncalibrated (protocol and panel).
- Protocol v1 fields only, so the current panel parser accepts the frames
  (`docs/PANEL-PROTOCOL.md`).

## 6. lnwatch and SLM repair

- lnwatch now reads both breath pages each beat: FRESH while the sample count
  moves, STALE after 1 s without a new sample or once its writer has exited,
  ABSENT with no page. A page caught mid-write keeps its last sample and ages
  to STALE. States go to its beat file and to slog2, never sample counts.
  In the twin bench, SIGSTOP on the real-time copy read STALE, then FRESH
  after SIGCONT (`heartbeat.json`).
- `config/slm/longnight.xml`: `repair restart` for lnwatch, lnbridge and
  ventd-rt; the aged copy restarts as before.
- `bench.py --fault lnwatch|lnbridge|rt` (the aged copy runs the fixed build so
  it never restarts on its own) kills the process with SIGKILL as root, checks
  the old pid is gone, then checks SLM started a new one while the other copy
  kept its pid, its restart count and its breath. `--repair-none` uploads the
  same config with repair none for that one component: it must stay down.
  Pids in the green records: lnwatch 7454742 to 7696406, lnbridge 9842704 to
  10076176 (the stream reconnected), real-time copy 12083225 to 12316697 with
  restarts = 1 on the panel; the aged copy kept its pid in all three.

## 7. The twin bench

- The aged copy and its warpd start together as counted runs do
  (`engine/guest/run1.sh`): warpd `--admit-only <launcher pid>`, warp-run
  `--one-thread --drop-abilities`. pidin shows the planned priorities and
  runmasks (`placement.txt`) and warpd's admitted pid (`admit.txt`); an
  outside process loading libwarp was refused (WARP LOST, exit 86).
- Frames for the site: `evidence/twin-bench/<run>/frames.jsonl` holds the
  state frames in order (hello, twin, fault, watchdog), `frame-kinds.json` the
  other kinds seen, without counts. Breath, date and heartbeat frames are real
  time and stay in `.private/`.

## Red logs, where a claim's red is an older record

- slog2 (item 3) and the card (item 5) are new outputs; their red is the
  same bench on the main branch, whose committed records hold no slog2 lines
  and carry `"receipt_sha256": null` with no forecast. The bench's own slog2
  checks fail on a run with no warpd lines (they are required, not optional).

## Reviews

Three Codex rounds (read-only, pinned bases 88eb10d..57a6138, 57a6138..4e64444,
4e64444..2459aa3), 28 findings in all, each checked against the code; every
one fixed except the three below. An automated security review also asked for
the swap token; it is in.

Accepted, with the reason:
- The launch hash is written by ln-c's run script, which lives outside this
  repository with the guest (licensed files). A record could be fooled only by
  swapping the image file by hand after launch.
- Image and manifest are published under a lock with two renames; a reader
  racing a concurrent rebuild of the same path could see a mixed pair. Only
  one builder runs here.
- A fault frame from an older run can reach the panel after a newer one only
  if the older log is unreadable for a moment and then readable again. A fix
  needs a run id in the protocol, which the panel's strict v1 parser rejects.

## Notes for other lanes

- Docs lane: `docs/QNX-MAP.md` rows "boot image", "ability drop" and "slog2"
  can move from PLANNED to WIRED with the files and evidence above.
- LN-WEB: the twin-bench frames above are ready to replay. The public panel
  must not send F; live control stays on the operator's Mac.
- On ln-c the console sometimes reported 1 for another nonzero exit status
  through `tools/guest.py`; `boot_check.py` reads the status the guest echoes.
- The site's how-it-works diagram (`web/site/src/how-diagram.ts`) now says
  SLM restarts the watchdog, bridge or real-time copy if one dies, and the
  aged copy after its fault; its guard test checks the four restarts. Changed
  in this lane with the orchestrator's OK, because this lane changed the facts.
- `tools/verify_evidence.py --prereg` fails on main and here alike, on LN-Q1's
  merge commit 6e484ce: both sides appended a PREREG section, and the merge
  put LN-DOCS's section before LN-Q1's, which the append-only rule rejects.
  This lane does not touch `docs/PREREG.md`.

## Not done

- In this earlier development run, the bench sent the request itself once
  both copies were ALIVE. [LN-FKEY](ln-fkey.md) later added the live panel
  control and the `--wait-for-f` bench mode.
- The boot bench's F key: no token is made at boot, so it refuses F until an
  operator installs one in `/root/.ln-ln-boot`. CHOSEN: live control stays
  behind the bench that makes and removes its own token.

## Reproduce

```sh
python3 -I engine/build.py
python3 -I tools/build_ifs_ln.py --out <guest dir>/ifs-ln.bin   # then boot the guest from it
python3 -I tests/guest/boot_check.py --expect pass --image <guest dir>/ifs-ln.bin
python3 -I tests/guest/ability.py
python3 -I tests/guest/bench.py                  # the twin bench with the F key
python3 -I tests/guest/bench.py --no-fkey        # the red
python3 -I tests/guest/bench.py --fault rt       # and lnwatch, lnbridge; add --repair-none for the red
```
