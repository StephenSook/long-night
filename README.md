# Long Night

A ventilator engineer sees today the day their machine would break after months without a restart, long before any patient is on it.

Built on QNX 8.0. A development and test tool, prototype, not for real-world use: it runs on QNX in QEMU on a Mac. The real long soak still runs for sign-off.

What runs and is proven today: `warpd`, a QNX resource manager, gives an unmodified program a virtual clock through `libwarp.so` (loaded with `LD_PRELOAD`) and jumps time only when every thread is waiting. Our demo service `ventd` (ventilator-style, with planted defects, not a medical device) fails on virtual day 170.666667 with its alarm-table defect and on day 248.551389 with its counter-wrap defect, and runs 3,652 days clean with both fixed. Each case gave the same result and the same normalized event hash in 5 of 5 runs (`evidence/counted-2/`, checked by `tools/verify_evidence.py`). The panel, the real-time and aged copies side by side, and the watchdog are not built yet; `docs/QNX-MAP.md` says which QNX features are wired and links each one's log.

Work in progress for the QNX Global Hackathon (December 2026). See `docs/PREREG.md` for the pass rules written before any counted run.

Licence: Apache-2.0. QNX is a trademark of BlackBerry Limited.
