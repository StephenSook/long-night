# Long Night website

Run the site from this directory with Node 22.13 or a newer LTS and Python 3.

```sh
npm ci
npm run dev
npm run lint
npm run test
npm run build
npm run preview
```

Vite builds separate HTML entries for Home, Evidence, Judge guide and Twin
panel. The preview resolves `/`, `/evidence`, `/judge` and `/panel`. For Vercel, set the
project root to `web/site`. The Vercel config serves `dist` with clean URLs.
The verifier needs a secure browser context such as HTTPS or localhost for
WebCrypto.

## Twin panel

Run `npm ci` and `npm run dev` here. Open `/panel` on the local site.

- Mock. From the repo root, run `python3 -I host/mock_lnbridge.py`.
  Use `--kill-stream-at 3` to test STREAM LOST or `--garbage-at 3` to
  test STREAM ERROR. Restart the mock to replay from the start.
- Guest. Start `lnbridge` on guest port 8080 when it is available. Forward
  that port to `127.0.0.1:8091` in QEMU. Use Setup to change the bridge address.

If the guest is unavailable, select **Replay the recorded run**. The
panel loads a verified model log and labels it REFERENCE MODEL.
See the [panel protocol](../../docs/PANEL-PROTOCOL.md).

## Evidence files

`public/evidence/manifest.json` lists the public logs, their source and
whether Home can replay them. To switch to guest evidence, add the guest
JSONL files and update the manifest. Use `qnx-guest` for guest logs whose
`guest_uname` starts with `QNX`. Use `reference-model` for model logs.
Set `replay` to true for the planted runs you want on Home, with one entry
per defect. Keep repeats and fixed cases on Evidence by setting it to false.

From the repository root, rebuild the original reference fixtures with
`python3 -m web.site.scripts.model_evidence`. This writes the model manifest,
the two model logs and `src/prereg.json` for the TypeScript browser verifier.
The script imports the evidence rules from `tools/verify_evidence.py`.
Regenerating the fixtures restores the model manifest. For a scratch run,
pass `--output` with a separate directory.

Verify either log on its own with the command on its card. A browser PASS
covers a single log. The Python verifier also supports a counted set from
the QNX guest. See [the evidence format](../../docs/EVIDENCE-FORMAT.md).

## Replay controls

On a large viewport, scroll through the clock or press Play. Play and the
other controls move the page with the playhead, so scroll and clock agree.
On a phone, use Play, the slider or the milestone buttons. The machine
screen stays in view while you use them. Use the arrow keys on the slider
to step one virtual week. Home and End go to the start and end. With
reduced motion, the clock opens on the final reading and the same
controls step back through the run without animation.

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

- `site.config.json`: `repoUrl` and `codelabUrl`. While `codelabUrl` is
  empty, no page mentions the codelab. Set it to an https link to add the
  codelab band on Home, the codelab stop on the Judge guide and the footer
  links. The blocks sit between `<!--codelab:start-->` and
  `<!--codelab:end-->` in the HTML.
- [The QNX map](../../docs/QNX-MAP.md) supplies the Home cards and their
  `PLANNED`, `WIRED` or `CUT` status. After editing the map, run
  `python3 -m web.site.scripts.qnx_map` from the repository root to update
  `src/qnx-map.json`. The host tests check that the files agree.
- `src/site-content.ts` fills both into the HTML at build time. The QNX
  map is drawn on the evidence page under `#qnx`.

## Search engines

Until submission day the site stays out of search. With `"indexable": false`
in `site.config.json`, every page carries
`<meta name="robots" content="noindex, nofollow">` and the build writes a
`robots.txt` that disallows all crawlers. To open the site, set
`"indexable": true`, update the test that pins it to false in
`tests/site-content.test.ts`, rebuild and redeploy. The tags go and
`robots.txt` allows all.

## Design notes

- Layout: `src/styles/base.css` (tokens, type, shared parts),
  `src/styles/home.css` and `src/styles/pages.css` (Evidence, Judge guide).
- Home scripts: `src/home.ts` starts the page. `src/home/player.ts` holds
  the selected run and the playhead. Each scene in `src/home/` draws from it.
  `src/replay-model.ts` holds the pure rules and has tests.
- State is never colour alone: PASS, FAIL, Planned, Wired, Reached and the
  failure state each carry an icon and a word.
- Text and ground pairs, contrast ratio: paper on night 13.38, lamp on ink
  11.96, ink on dusk 9.37, paper on twilight 7.79, ok on ink 8.68, alarm on
  ink 6.25, paper on alarm-deep 4.81, ink on dawn 14.36.

## Art and licences

The window, the machine, the defect icons and the mark were drawn for this
site in SVG and CSS. Two files are labelled placeholders for final images
and are not linked from any page: `public/art/PLACEHOLDER-social-card.svg`
and `public/art/PLACEHOLDER-hero-ward-at-night.svg`.

The build ships license notices for Lenis, GSAP and the self-hosted OFL
fonts (Bricolage Grotesque, Inter, IBM Plex Mono) under `dist/licenses`.
GSAP uses its [Standard No Charge license](https://gsap.com/standard-license/).
