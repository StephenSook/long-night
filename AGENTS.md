# AGENTS.md: Long Night

Guidance for anyone (human or coding agent) building in this repo.

## What this is
Long Night lets an engineer watch their QNX program live through months of virtual uptime, so a bug that only shows up on day 170 or day 248 can be found early. It replaces the program's sense of time with a virtual clock served over QNX message passing, so the program's own binary runs without source changes, within the limits listed in `docs/coverage.json` (for example, static binaries and inline cycle-counter reads are not covered). How much faster than real time a run goes is measured per run and stated only where measured. It is a prototype for development and testing, not for real-world use. The real long soak still runs for sign-off.

## Layout
- `libwarp/`: C, loaded with `LD_PRELOAD`; turns the program's clock reads and timed waits into messages to `/dev/warp`.
- `src/warpd/`: C++20 resource manager `/dev/warp`, the virtual clock authority (deadline-ordered replies, clock page, event log).
- `src/warp-run/`, `src/warpctl/`: launcher and control CLI.
- `src/ventd/`: a small ventilator-style test program with planted, labelled defects (`table`, `wrap`, `none`).
- `src/watchdog/`, `src/bridge/`: watchdog and the stream to the panel.
- `config/`: SLM config, boot image snippets.
- `scenarios/`: run definitions.
- `tests/host/`, `tests/target/`, `tests/planted/`: host unit tests, on-target tests, planted failures.
- `tools/`: guest driver, evidence verifier, number drift gate, licence and banned-API checks, ELF symbol tools.
- `host/`: forecast, report card, reference model (Python).
- `web/`: replay page, live panel, judge page.
- `codelab/`: our codelab draft.
- `docs/`: PREREG, ADRs, coverage register, assumptions, prior art.

## Build and test
Host (macOS or Linux):
```
cmake -S . -B build-host -G Ninja && cmake --build build-host && ctest --test-dir build-host --output-on-failure
python3 -m pytest -q tests/host
```
QNX target (needs the QNX SDP 8.0; never in hosted CI):
```
source ~/qnx800/qnxsdp-env.sh
make -C qnx
```
Run on the guest with `python3 -I tools/guest.py push|run|pull`; `run` exits with the guest command's own exit code.

## Code rules
- C11 for `libwarp`, C++20 elsewhere, built with `qcc`/`q++` for `gcc_ntox86_64` with `-D_QNX_SOURCE` (GCC 12.2). Not available there: `std::format`, `std::jthread`, `<expected>`; do not use `-std=gnu++20`.
- Every wrapper in `libwarp` has an on-target test and a mutant build that proves the test fails without it. `docs/coverage.json` is the register; a row without both logs is UNCOVERED.
- Priorities live in `src/common/priorities.h` and match `docs/adr/0001-priorities.md`.
- Never used: APS, PPS, HAM, io-pkt, Qnet, syslogd, `InterruptAttach()`.

## Never commit
QNX SDP files, QNX binaries, boot images, disk images, `~/.qnx`, licence keys, credentials, kernel traces, or per-wake timing of QNX itself. `tools/check_repo.py` enforces this.

## Evidence rules
- Results are about our own software. No timing or performance claims about QNX components and no comparison with other operating systems.
- A number appears in a README, page or film only if `python3 tools/verify_evidence.py` recomputes it from a committed log.
- Planted defects are labelled planted wherever they are shown.

## Commits
One logical change per commit; stage named paths only; no AI co-author trailers or "generated with" lines.
