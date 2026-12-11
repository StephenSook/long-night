# AGENTS.md: Long Night

Build and test guidance for the Long Night prototype.

## Layout
- `probes/`: QNX probe source and guest drivers.
- `scenarios/`: run definitions.
- `tests/host/`: host unit tests.
- `tools/`: guest driver, evidence verifier, number drift gate, licence and banned-API checks, ELF symbol tools.
- `host/`: Python reference model and forecast.
- `web/site/`: replay, evidence and judge pages.
- `docs/`: pre-registration, probe results, evidence format and QNX map.

## Build and test
Run the host checks from the repository root with Python 3.

```sh
python3 -I tools/check_repo.py
python3 tools/check_banned_api.py
python3 -m unittest discover -s tests/host -v
python3 tools/numbers.py --check
```

Run the site checks with Node 22.13 or a newer supported LTS release.

```sh
cd web/site
npm ci
npm run lint
npm run test
npm run build
```

Build the probes from the repository root inside the `qnx-dev` container
with QNX SDP 8.0. Keep the SDP out of hosted CI.

```sh
source ~/qnx800/qnxsdp-env.sh
make -C probes
```

The build puts binaries in `build-qnx/probes/`. Use `python3 -I tools/guest.py`
with `push`, `run` or `pull` to work with the guest. The `run` command returns
the guest command's exit code. See [the probe results](docs/ASSUMPTIONS.md).

## Code rules
- C11 for `libwarp`, C++20 elsewhere, built with `qcc`/`q++` for `gcc_ntox86_64` with `-D_QNX_SOURCE` (GCC 12.2). Not available there: `std::format`, `std::jthread`, `<expected>`; do not use `-std=gnu++20`.
- Add an on-target test and a mutant build for each `libwarp` wrapper. The test must fail when the wrapper is disabled.
- Check thread priorities with `pidin` on the guest.
- Never used: APS, PPS, HAM, io-pkt, Qnet, syslogd, `InterruptAttach()`.

## Never commit
QNX SDP files, QNX binaries, boot images, disk images, `~/.qnx`, licence keys, credentials, kernel traces, or per-wake timing of QNX itself. `tools/check_repo.py` enforces this.

## Evidence rules
- Results are about our own software. No timing or performance claims about QNX components and no comparison with other operating systems.
- A number appears in a README, page or film only if `python3 tools/verify_evidence.py` recomputes it from a committed log.
- Planted defects are labelled planted wherever they are shown.

## Commits
One logical change per commit; stage named paths only; no AI co-author trailers or "generated with" lines.
