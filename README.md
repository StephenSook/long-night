# Long Night

A ventilator engineer sees today the day their machine would break after months without a restart, long before any patient is on it.

Built on QNX 8.0. A development and test tool, prototype, not for real-world use: it runs on QNX in QEMU on a Mac. The real long soak still runs for sign-off.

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
