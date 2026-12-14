# Long Night website

Run the site from this directory with Node 22.13 or later in the 22.x series,
or Node 24 or later, and Python 3.

```sh
npm ci
npm run dev
npm run lint
npm run test
npm run build
npm run preview
npm run e2e:install
npm run e2e
```

`npm run e2e` runs the browser checks against the built site: axe on every
page, Chromium and WebKit, 1440 and 390 px wide, and reduced motion. Run
`npm run build` first. `npm run e2e:install` downloads the two test
browsers once. The checks save screenshots in `e2e-shots/`.

Vite builds separate HTML entries for Home, Evidence, Judge guide and Twin
panel. The preview resolves `/`, `/evidence`, `/judge` and `/panel`. For Vercel, set the
project root to `web/site`. The Vercel config serves `dist` with clean URLs.
The verifier needs a secure browser context such as HTTPS or localhost for
WebCrypto.

## Twin panel

The panel opens on a replay of a recorded bench on the QNX guest. The
frames are real: the PIDs, the restart counts, the planted fault and the
watchdog states are what `lnbridge` sent. The breath lines are a picture,
because the benches saved no breath samples, and the panel says so. The
replay holds no guest date frame, so no public page pairs a real date with
a virtual day. The page sets the pace of the replay.

- A public page calls no local address by itself. Use **Setup** to connect
  to a live bridge, or add `?live=1`.
- A page served from this machine (`localhost`, `127.0.0.1` or `[::1]`)
  tries the live bridge at `http://127.0.0.1:8091` first. If nothing
  answers, the recorded bench plays. Add `?source=replay` to skip the try.
- Mock. From the repo root, run `python3 -I host/mock_lnbridge.py`.
  Use `--kill-stream-at 3` to test STREAM LOST or `--garbage-at 3` to
  test STREAM ERROR. Restart the mock to replay from the start.
- Guest. Start `lnbridge` on guest port 8080. Forward that port to
  `127.0.0.1:8091` in QEMU.

The guest date appears only in LIVE mode on a page served from this
machine. See the [panel protocol](../../docs/PANEL-PROTOCOL.md).

To add a bench, add one entry to `benches.json` (its id, a title, its
folder under `evidence/`, the small text records to show, and the receipts
file if it has one). Then run, from the repository root,
`python3 -m web.site.scripts.bench_evidence`. The panel opens on
the bench named in `default`. The script keeps state frames only (hello, twin, fault,
watchdog) and refuses a guest date frame. A fault frame that carries a
receipt hash shows it on the card. A forecast interval in the frame is kept in
the record and left off the card. A restarted
copy with a different binary prefix gets its own line in the record.

## Evidence files

The counted QNX guest logs are the default on every page. The host model is
the labelled second choice.

- `public/evidence/counted-3/` is a lossless pack of the 15 logs in
  `evidence/counted-3/`. The five logs of a case differ only in their first
  line, so the pack holds each case's other lines once (`table.body.jsonl`,
  `wrap.body.jsonl`, `none.body.jsonl`) and each run's own first line
  (`index.json`). The browser joins the two, checks the SHA-256 of the
  result against `log_sha256` from the runner's receipt, and recomputes the
  normalized event hash. From the repository root,
  `python3 -m web.site.scripts.guest_evidence` writes the pack and
  `--check` fails if it is stale. The host tests run that check.
- `public/evidence/manifest.json` lists the host model logs.
  `python3 -m web.site.scripts.model_evidence` writes them and
  `src/prereg.json`. The script imports the evidence rules from
  `tools/verify_evidence.py`. For a scratch run, pass `--output` with a
  separate directory.
- `public/evidence/bench/index.json` holds the recorded bench frames for
  the panel and for the twin lines on Home.

Home replays the first run of each planted case. The receipt names the
run and says what the browser checked. A line that names the host model
appears only after the model log is loaded and holds the same event hash.
The alarm-table hash is the same on all five guest runs and on the model.
The signed-counter logs are not: the guest program checks its counter each
time it wakes, one virtual minute apart, and logs the wrap on day
248.551389, and the model stops on the exact tick, day 248.551348. The
site claims no shared hash for that case.

The log's `started_utc` is shown on the receipt as a record of when the
run was made. No page shows a duration or works one out.

Use the Python verifier for the full check: the command on the evidence
page checks all 15 logs and their receipts. See [the evidence format](../../docs/EVIDENCE-FORMAT.md).

## Replay controls

On a large viewport, scroll through the clock or press Play. Play and the
other controls move the page with the playhead, so scroll and clock agree.
On a phone, use Play, the slider or the milestone buttons. The machine
screen stays in view while you use them. Use the arrow keys on the slider
to step one virtual week. Home and End go to the start and end. With
reduced motion, the clock opens on the final reading and the same
controls step back through the run without animation.

Under the clock are two breath lines. The real-time line always moves. The
aged line moves with the playhead and goes flat on the failure day, then
the "SLM restarted it" stamp lands. These states come from the recorded
bench, and they show only for a run that fails with that bench's defect on
that bench's virtual day. The line shapes are a picture.

Picking a defect re-aims the clock, the stack and the receipt at that run.
The stack replays the picked run when it comes into view. The stack falls
on the failure day from the log. The run ID seeds how the blocks land.

## Night shutter

The shutter shows once per browser session on Home. Its progress counts
real work: fonts, log downloads and hash checks. It never blocks: Skip,
Escape and two timers open it. A link with a hash, such as `/#run`, skips
it. Add `?shutter=on` to see it again or `?shutter=off` to skip it. With
reduced motion it fades.

## Content files

- `site.config.json`: `repoUrl`, `siteUrl` and `codelabUrl`. `siteUrl` is
  the public address, used for the link preview tags. While `codelabUrl` is
  empty, no page mentions the codelab. Set it to an https link to add the
  codelab band on Home, the codelab stop on the Judge guide and the footer
  links. The blocks sit between `<!--codelab:start-->` and
  `<!--codelab:end-->` in the HTML.
- [The QNX map](../../docs/QNX-MAP.md) supplies the cards on Evidence and their
  `PLANNED`, `WIRED` or `CUT` status. After editing the map, run
  `python3 -m web.site.scripts.qnx_map` from the repository root to update
  `src/qnx-map.json`. The host tests check that the files agree. To flip a
  row from Planned to Wired, change its status cell in the map and run the
  script. Text in backticks is drawn as code. A card shows the first
  sentence and folds the rest under More.
- `src/how-diagram.ts` draws the How it works diagram into Home at build
  time, in a wide and a tall layout. Each label lists where the code holds
  it, and `tests/how-diagram.test.ts` greps every one.
- `public/art/og.png` is the 1200x630 link preview image, built from two
  real frames of the site. To rewrite it, build, then run
  `OG_WRITE=1 npm run e2e -- og.e2e.ts --project=chromium-1440`, then build
  again.
- `src/site-content.ts` fills both into the HTML at build time. The QNX
  map is drawn on the evidence page under `#qnx`.

## Search engines

Until submission day the config asks search engines to stay away. With
`"indexable": false` in `site.config.json`, every page carries
`<meta name="robots" content="noindex, nofollow">` and the build writes a
`robots.txt` disallow rule. These are directives; crawlers that ignore them
are not stopped. To open the site, set
`"indexable": true`, update the test that pins it to false in
`tests/site-content.test.ts`, rebuild and redeploy. The tags go and
`robots.txt` allows all.

## Design notes

- Layout: `src/styles/base.css` (tokens, type, shared parts),
  `src/styles/home.css`, `src/styles/pages.css` (Evidence, Judge guide) and
  `src/styles/panel.css`.
- Home scripts: `src/home.ts` starts the page. `src/home/player.ts` holds
  the selected run and the playhead. Each scene in `src/home/` draws from it.
  `src/replay-model.ts` holds the pure rules and has tests.
- State is never colour alone: PASS, FAIL, Planned, Wired, Reached and the
  failure state each carry an icon and a word.
- Text and ground pairs, contrast ratio: paper on night 13.38, lamp on ink
  11.96, ink on dusk 9.37, paper on twilight 7.79, ok on ink 8.68, alarm on
  ink 6.25, paper on alarm-deep 4.81, ink on dawn 14.36.

## Art and licences

The window, the machine, the defect icons, the diagram and the mark were
drawn for this site in SVG and CSS.

The build ships license notices for Lenis, GSAP and the self-hosted OFL
fonts (Bricolage Grotesque, Inter, IBM Plex Mono) under `dist/licenses`.
GSAP uses its [Standard No Charge license](https://gsap.com/standard-license/).
