# Long Night

A ventilator engineer sees today the day their machine would break after months without a restart, long before any patient is on it.

Built on QNX 8.0. A development and test tool, prototype, not for real-world use: it runs on QNX in QEMU on a Mac. The real long soak still runs for sign-off.

What runs and is proven today: `warpd`, a QNX resource manager, gives an unmodified program a virtual clock through `libwarp.so` (loaded with `LD_PRELOAD`) and jumps time only when every thread is waiting. Our demo service `ventd` (ventilator-style, with planted defects, not a medical device) fails on virtual day 170.666667 with its alarm-table defect and on day 248.551389 with its counter-wrap defect, and runs 3,652 days clean with both fixed. Each case gave the same result and the same normalized event hash in 5 of 5 runs (`evidence/counted-3/`, checked by `tools/verify_evidence.py --counted`; the earlier set `evidence/counted-2/` predates the launch guards and is kept as history). On the guest, the bench (`tests/guest/bench.py`) runs a real-time copy and an aged copy of the same `ventd` file side by side under our own SLM configuration, with a watchdog on a private pulse timer and `lnbridge`, a read-only event stream for the panel. When the aged copy fails on its virtual day 170.666667, SLM restarts only that copy, through its dependency on a fresh `warpd` run; the real-time copy never restarts (`evidence/bench/`). The bench is a development run and is never counted. It stops its last aged run when it ends; that run is marked STOPPED BY BENCH in the bench's `teardown.txt` and `runs.json`, and its NO_FAILURE footer is not a result. The panel that draws the stream is built on its own branch. `docs/QNX-MAP.md` says which QNX features are wired and links each one's log.

Work in progress for the QNX Global Hackathon (December 2026). See `docs/PREREG.md` for the pass rules written before any counted run.

## Twin panel

Run `npm --prefix web/site ci`, then `npm --prefix web/site run dev`.
Open `/panel` on the local site.

- Mock. From the repo root, run `python3 -I host/mock_lnbridge.py`.
  The panel labels the reference-model run REPLAY.
- Guest. Start `lnbridge` on guest port 8080 when it is available. Forward
  that port to Mac port 8091 in QEMU. The panel connects to
  `http://127.0.0.1:8091` by default.

See the [panel protocol](docs/PANEL-PROTOCOL.md).

Licence: Apache-2.0. QNX is a trademark of BlackBerry Limited.
