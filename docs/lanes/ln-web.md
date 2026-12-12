# Lane LN-WEB: the Long Night site

> Update 2026-12-12 (LN-P5W): the site was deployed after this note (https://long-night-web.vercel.app answered on 2026-12-12), README and JUDGES no longer say the site shows only the reference model, and the newer bench is the `/panel` default replay in source (`e7723de`, live after the next deploy). The note below is kept as written.

Branch `lane/ln-web`. This note lists what the lane changed on the site, where
the code is, and where the proof is. The shared files (README, JUDGES, the QNX
map) are updated from it after the merge. Nothing was deployed from this branch.

Prototype, not for real-world use. The ventilator-style test program is not a
medical device.

## What is new

### 1. The counted QNX guest logs are the default on every page

- **Pack.** `web/site/scripts/guest_evidence.py` `build()` packs the 15 logs of
  `evidence/counted-3/` without loss. The five logs of a case differ only in
  their first line (the header). The pack holds each case's other lines once
  (`web/site/public/evidence/counted-3/{table,wrap,none}.body.jsonl`) and each
  run's header line (`index.json`). Before writing, the script checks each log:
  its SHA-256 equals `log_sha256` on the runner's receipt, `tools/verify_evidence.py`
  reads it and its day rule passes, and its body equals the case body byte for
  byte. It first runs the full counted check, the command in JUDGES.md.
  `--check` fails if the committed pack is stale.
- **Browser check.** `web/site/src/evidence.ts` `loadGuestPack()` rebuilds each
  log as header + newline + body, checks the SHA-256 of those bytes against the
  receipt, and recomputes the normalized event hash (`readBody()`), the same
  hash the Python verifier checks. A failed check fails that run's row. A pack
  with a missing case, or with fewer than five runs in a case, is refused, so a
  short pack cannot read as a full pass.
- **Limit of the browser check.** The receipt hashes the browser checks
  against ship with the site, in the pack. Someone who could change the site
  could change both. The evidence page says so, and points to the Python check,
  which reads the receipts from the repository.
- **Home.** `web/site/src/home.ts` `start()` loads the guest logs first and
  replays run 1 of each planted case. The label reads `REPLAY · QNX GUEST LOG`.
  `#source-toggle` switches to the host model, labelled
  `REFERENCE MODEL, not a QNX run`, and back.
- **Receipt.** `web/site/src/home/receipt.ts` `receiptChecks()` lists only
  checks that ran. "Same event hash on 5 of 5 guest runs and on the host model"
  appears only after the model log is loaded and holds the same hash.
- **Same hash, and where there is none.** The alarm-table hash
  `b7fa115f14a21f4d1e9f37e0faf34802dbd7a0b5318f150ef624bad4c4d11ddb` is the
  same on all 5 guest runs and on the model log. The site says so on the
  receipt and on `/evidence`. The signed-counter (wrap) case gets no same-hash
  claim with the model: the guest logs fail on day 248.551389 and the model log on day
  248.551348. `/evidence` says why (`evidence-page.ts` `compare()`): the guest
  program checks its counter each time it wakes, one virtual minute apart
  (`ventd/ventd.c` main loop; counted runs use `--period-ms 60000`), and the
  model stops on the exact tick (`host/refmodel.py` `_wrap_events()`).
  Wherever the guest is the source, the wrap day reads 248.551389.
- **started_utc.** Shown once on the receipt as "Recorded (UTC)". No page
  shows or computes a duration, a rate or a speed.
- **Evidence page.** `web/site/src/evidence-page.ts` `guestCard()` draws one
  card per case with its five runs. The status line reads
  "15 QNX guest logs rebuilt and checked in this browser: 15 PASS, 0 FAIL."
  The host model sits in a closed fold. The engine-limit sentences that were on
  Home are in the fold `#limits`.

### 2. The twin panel is linked and opens on the recorded bench

- **Frames.** `web/site/scripts/bench_evidence.py` `build()` copies the state
  frames of the benches listed in `web/site/benches.json` into
  `web/site/public/evidence/bench/index.json`. It keeps hello, twin, fault and
  watchdog frames as recorded and refuses a guest date frame. Today it holds
  `evidence/bench/bench-20261211T065311Z` (default) and
  `evidence/film/ln-t1-20261211T073206Z`.
- **Replay.** `web/site/src/panel.ts` `replay()` plays those frames through the
  live protocol parser (`web/site/src/bench.ts` `readBenches()`). The PIDs, the
  restart counts, the fault and the watchdog states are as recorded: real-time
  PID 22147102 with restarts 0 from first frame to last; aged PID 22253601,
  then 22392864 with restarts 1; fault card on virtual day 170.666667;
  watchdog UP, DOWN, UP. `benchSteps()` turns the frames into six steps a judge
  can click. `drawLedger()` prints the record under the traces.
- **Illustrative parts.** The breath lines are a picture. The benches saved no
  breath samples. The panel says "Breath shapes are illustrative."
- **Live bridge.** `web/site/src/panel-protocol.ts` `startMode()`: a public
  page opens on the replay and calls no local address. Setup, or `?live=1`,
  connects to a bridge. A page served from this machine tries the bridge first
  and falls back to the replay, so `tests/guest/film_take_ln.py` works as before.
- **Links.** Every nav and footer links `/panel`. The judge guide's second stop
  is the panel.
- **One entry later.** A new bench is one entry in `web/site/benches.json` and
  one run of the script. A fault frame with `receipt_sha256` or
  `forecast_interval` shows both on the card (`showFault()`). A restart into a
  different binary gets its own line (`benchStory()` `newBinary`).

### 3. Home

- Poster line `<h1>See the day it breaks.</h1>`, kicker "For engineers who keep
  ventilators running", the long sentence as the lede (`web/site/index.html`).
- Two breath lines under the clock (`web/site/src/home/twins.ts`). The
  real-time line always moves. The aged line moves with the playhead and goes
  flat on the failure day, then "SLM restarted it" lands. The states come from
  the recorded bench, and `match()` shows them only for a run that fails with
  that bench's defect on that bench's virtual day, and only when the QNX guest
  log is the source. For the signed-counter case, and for the host model, the
  strip is hidden and a line says why.
- The defect cards and the failure milestone show the failure day to six
  places (248.551389 for the guest, 248.551348 for the model). The large clock
  digits stay at two places.
- How it works is an inline SVG diagram built at build time
  (`web/site/src/how-diagram.ts`), wide and tall. Every label lists where the
  code holds it; `web/site/tests/how-diagram.test.ts` greps each one. Each edge
  names the part it leaves and the part it reaches, and the build fails if a
  layout draws it from another box.
- The red failure milestone reads "× Failed here", not "✓ Reached"
  (`home/clock.ts`). "The real long soak still runs for sign-off" appears once.
- The days stack shows an outline for every week before it plays
  (`home/stack.ts`), with a line such as "24 full virtual weeks, then day 170.67".
- The two `PLACEHOLDER-*.svg` files are gone. The section edges overlap their
  neighbours by one pixel, so no seam line shows (`styles/base.css` `.edge`).

### 4. Judge guide

Five stops (`web/site/judge.html`). Stop 1 checks the 15 guest logs on the
page itself (`judge-page.ts`) and links `/evidence#guest`. Stop 2 is the twin
panel. The model is named only as the second source.

### 5. Smaller fixes

- Open Graph and Twitter card tags on every page (`site-content.ts`
  `socialTags()`), with `siteUrl` in `site.config.json`. The image
  `web/site/public/art/og.png` (1200x630) is built from two real frames of the
  site by `web/site/e2e/og.e2e.ts`.
- `web/site/vercel.json` serves `/evidence/*.jsonl` as `text/plain`, so
  "Open raw log" shows the file. NOT VERIFIED on Vercel: nothing was deployed.
  Check the header on the first deploy.
- The QNX rows keep code spans (`scripts/qnx_map.py` keeps backticks,
  `site-content.ts` `withCode()`), so `on -R` reads as a command. A row shows
  one or two sentences and folds the rest under More (`qnxList()`).
- The QNX rows were already data-driven. To flip a PLANNED row: change its
  status cell in `docs/QNX-MAP.md`, run `python3 -m web.site.scripts.qnx_map`.
  `tests/host/test_qnx_map.py` fails if the two disagree. The script now
  accepts a reworded second column heading.

### 6. Gates

- `@axe-core/playwright` and `@playwright/test` are dev dependencies.
  `web/site/e2e/site.e2e.ts` runs axe on every page and state, in Chromium and
  WebKit, at 1440x900 and 390x844, plus reduced motion. CI runs it after the
  build (`.github/workflows/ci.yml`, job `web`).
- Found and fixed by these gates: Home was 20 px wider than a 390 px screen;
  the twins did not draw until the playhead moved; the phone header and the
  Setup form ran off the screen.

## Evidence

| What | Red | Green |
|---|---|---|
| Guest pack and bench frames match the committed evidence | `evidence/ln-web/pack-red.txt` (3 planted changes, each refused); the host tests plant two more | `evidence/ln-web/pack-green.txt` |
| Browser tests, axe included | `evidence/ln-web/e2e-red-chromium-1440.txt`, `evidence/ln-web/e2e-red-phone-overflow.txt` | `evidence/ln-web/e2e-green.txt` (60 passed), and the same job green in CI |
| Unit tests, with the tamper cases for the pack loader and the bench reader | the cases named "fails a run whose header changed", "refuses a guest date frame" and "fails a label whose proof is not in the code" assert the refusals | `evidence/ln-web/unit-green.txt` |
| Lighthouse | not applicable | `evidence/ln-web/lighthouse.txt` |

Lighthouse ran headless from the command line with the Chromium that
Playwright installs: accessibility 100 and best practices 100 on all four pages
at desk and phone profiles. SEO reads 69 because the site still asks search
engines to stay away (`indexable: false`).

## Second-model review

Two adversarial passes by a second model family. The first, over
`88eb10d..71b7743`, found eight items. Fixed: a short pack passing as complete; bench states shown beside
the host model; the phone diagram drawing the breath pages from the watchdog;
the link preview image not saying the line shapes are illustrative; a fallback
test that could pass without the bridge being tried. Changed in part: the
failure day now shows to six places on the defect cards and the failure
milestone. The second pass, over the fixes, found four more, all fixed: Home
accepted an index that had lost the fixed-build case; the packer did not see a
log that had no receipt; the restart line for screen readers stayed after a
switch to the host model; the diagram check let an edge pass through another
box. Kept as is from the first pass, with the reason:

- "Same event hash on 5 of 5 guest runs" stays for the signed-counter case. It
  is a claim about the five guest runs only, the browser checks it, and the
  Python verifier prints the same. The claim the site does not make for that
  case is a hash shared with the model.
- `?live=1` still connects without a click. It is the documented way to point
  a public copy of the panel at a bench.
- The watchdog row of the QNX map names its own period and limit. That text
  comes from `docs/QNX-MAP.md`, which this branch does not edit.

## Not done, and why

- **Deploy.** Not done in this branch. After the deploy, check: the `.jsonl`
  content type, the link preview on one share, and that `/panel` makes no
  request to `127.0.0.1`.
- **A newer bench on the panel** (a restart into the fixed build, with the event
  hash and the forecast on the card). Waits for that bench's evidence. It is
  one entry in `web/site/benches.json`.
- **Breath samples.** Still a picture. No bench saved breath samples (FORCED by
  the data), and real periods side by side would invite the sum the licence
  forbids.
- **Phone performance on `/evidence` and `/judge`.** Lighthouse reads 84 on the
  phone profile: the page checks about 2 MB of logs on the main thread. A
  worker would move that off the main thread. CHOSEN: not built.
- **Sound choice, drag dial, soak shader, physics stack** from the reference
  site. CHOSEN cuts, as before.

## For the shared files

- Home, the evidence page and the judge guide no longer say the site shows only
  the reference model. README and JUDGES lines that say so are stale.
- `/panel` is now a judge stop. JUDGES.md can link it as the place to see the
  recorded restart.
- If later work changes what is counted, the three sentences in
  `web/site/evidence.html` `#limits` need the same change, and
  `web/site/tests/pages.test.ts` pins them.
