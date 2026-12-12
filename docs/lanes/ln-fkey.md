# Lane LN-FKEY: the F key in the live panel

Branch `lane/ln-fkey`. Before this lane, the bench pressed F itself
(`tests/guest/bench.py` `post_swap()`), and the panel had no F control. Now a
person presses F, or clicks "Run the fixed build (F)", in the live panel on
the bench machine. The aged copy's next start then runs `ventd-fixed`. The
public site opens on the replay and shows no F control there.
Prototype, not for real-world use.

## What is new, in one table

| Item | Status | Where in the code | Green | Red |
| --- | --- | --- | --- | --- |
| 1. Panel F control, live only | DONE | `web/site/src/panel-fkey.ts` `fkeyView()`, `isFKeyPress()`, `swapRequest()`, `describeSwapAnswer()`, `sendSwap()`, `restartLine()`; `web/site/src/panel.ts` `drawFKey()`, `pressF()`, the `keydown` listener; `web/site/src/panel-protocol.ts` `onBenchMachine()`; `web/site/src/styles/panel.css` `.panel-fkey` | `evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/` (39 of 39 checks; `browser/answers.json`) | `evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/browser/answers.json` (no token, wrong token: 403); `evidence/fkey-panel/browser-checks-20261212T030722Z/replay.json` |
| 2. CORS preflight on lnbridge | DONE | `engine/lnbridge/main.cpp` `answer_preflight()`, `handle_request()` | `evidence/fkey-panel/browser-checks-20261212T030722Z/cors.json` (after); `tests/host/test_lnbridge.py` `SwapTest` preflight tests | `evidence/fkey-panel/browser-checks-20261212T030722Z/cors.json` (before: the browser drops the POST); on the old source the new host preflight tests failed (11 failures, tests and subtests) |
| 3. Bench `--wait-for-f SECONDS` | DONE | `tests/guest/bench.py` `wait_for_f()`, `bridge_swaps()`, `answer_from_log()`, `run_bench()`, `main()` | `evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/` (39 of 39 checks; `browser/answers.json`) | no no-F `--wait-for-f` run was recorded on the guest (CHOSEN: the no-F branch is the existing `twin-nofkey` path, red in `evidence/twin-bench/twin-nofkey-20261211T192416Z/`, plus one new check); host tests `PanelFTest` |
| 4. Evidence on the ln guest | DONE | `tests/guest/fkey_panel.py` `run_bench()`, `run_checks()`; `web/site/e2e/fkey.live.ts`; `web/site/playwright.live.config.ts` | `evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/` (39 of 39 checks; `browser/answers.json`) | `evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/browser/answers.json` (no token, wrong token: 403), `evidence/fkey-panel/browser-checks-20261212T030722Z/` |

## 1. The panel

- The F block exists only when the panel is served from this machine
  (`localhost`, `127.0.0.1`, `[::1]`), the bridge it reads is on this machine
  too, and a live hello arrived on the current connection. Setup accepts
  private network addresses for reading a stream, but the token is never sent
  to a bridge off this machine. A replay, a recorded bench and the public site
  build no F block,
  and F there sends nothing (`fkeyView()`; unit tests and
  `evidence/fkey-panel/browser-checks-20261212T030722Z/replay.json`).
- The button is enabled only while the stream is LIVE. The F key works when
  focus is not in a field: the token is hex and holds `f`, so typing it never
  presses F (`isFKeyPress()`).
- The token field is a password field. Its value is kept in `sessionStorage`
  under `longnight.swapToken` and nowhere else: never in a URL, never logged.
  An empty field sends no header, so the bridge's own "no token" refusal is
  what the operator sees.
- The request is `POST /swap-fixed` on the bridge's origin, no body, the token
  only in `X-Swap-Token`, `credentials: 'omit'`, `referrerPolicy:
  'no-referrer'`, `redirect: 'error'` (`swapRequest()`).
- Answers, in plain words (`describeSwapAnswer()`):

  | Bridge answer | Panel says |
  | --- | --- |
  | 200, `warpctl_exit` 0 | Requested at virtual day X. The aged copy's next start runs the fixed build. |
  | 403, no or wrong token | Refused: no token, or a wrong one. |
  | 403, peer rule | Refused: only this Mac's forward may press F. |
  | 403, Origin rule | Refused: this page may not press F. |
  | 409, a request already running | Already requested. The bridge is still asking warpd. |
  | 409, `warpctl_exit` 1 | Refused by warpd: (warpctl's reason). |
  | 503, `warpctl_exit` 86 | No aged run is open. Nothing was requested. |
  | no answer (refused connection or preflight) | No answer from the bridge. |

  After a 200 on the same connection, a second press sends nothing and says
  "Already requested." An answer that arrives after a reconnect changes
  nothing on the new connection."
- After the restart: once the aged twin is ALIVE again with a higher restart
  count, the panel shows "Restarted on the fixed build. SHA-256 prefix NEW,
  was OLD." It says "the same build" when the hash did not change, and never
  calls a build fixed when the hash before F was unknown (`restartLine()`).
- The Setup note now says the F key is the one request a live panel sends
  (`web/site/panel.html`).

## 2. CORS

A `fetch()` with `X-Swap-Token` is preflighted with `OPTIONS`. lnbridge used
to answer every `OPTIONS` with 400, so a browser could never send F. Now
`OPTIONS /swap-fixed` gets 204 with `Access-Control-Allow-Origin` naming the
page's own origin (never `*`), `Access-Control-Allow-Methods: POST`,
`Access-Control-Allow-Headers: X-Swap-Token` and `Vary: Origin`, only when the
request comes through the host's forward, its `Origin` is `http://127.0.0.1`
or `http://localhost` (any port), and it asks for `POST`. Anything else gets
403 with no CORS header. A preflight carries no token and never runs warpctl;
the POST is still checked in full. `OPTIONS` on any other path stays 400.

The reply is built by appending, because the QNX toolchain's GCC flags a
literal + `std::string` under `-Warray-bounds` with `-Werror` (commit
`3ef39b8`; the host build was clean before it).

## 3. The bench

`python3 -I tests/guest/bench.py --wait-for-f SECONDS` never presses F. Once
both copies are ALIVE it reads the stream and, at most once a second, the
bridge's log (`lnbridge: swap-fixed: warpctl exit N: ...`). It stops waiting at
an F that warpd recorded (exit 0), at the aged copy's fault, or at the bound.

- The bench cannot tell who pressed. `fkey.json` says `"pressed_by": "outside
  the bench"`, carries the answer rebuilt from the bridge's log line (`"from":
  "lnbridge.err"`), and lists every warpctl the bridge ran, read again at the
  end (`bridge_swaps_at_end`; `null` if that log could not be pulled). The
  panel's own record is `browser/answers.json`: its 200 body equals the
  bridge's one warpctl run word for word, virtual day included, and the
  planted-refusal check requires exactly one warpctl run in the whole bench.
- With an F: the run is checked as the F-key bench. Without one: as the red
  no-F bench, plus one check that the bridge's own log (which must have been
  pulled) shows no warpctl run. Its folder would be `twin-nofkey-panel-*`.
- An F pressed after the wait ended is not relabelled; it fails that run's
  checks (`bridge_swaps_at_end` shows it), so it can never pass as green.
- `runs.json` entries carry `"f_mode": "wait-for-f"`.
- The wait ends only between frames, and `Stream.until()` now carries a frame
  cut short by any return (the deadline, an abort) to the next call, instead
  of dropping it. Both have host tests that fail on the old code.
- Evidence goes to `evidence/fkey-panel/` with its own `runs.json`, so
  `evidence/twin-bench/` and its `runs.json` are untouched.
- `--wait-for-f` with `--no-fkey`, with `--fault`, or with a bound of 0 or
  less is a usage error (exit 2).

## 4. Evidence

Both folders were recorded at `d32e7ce` (the bench at the commit its
`build-record.json` names), on the ln guest (QNX 8.0 x86_64 under QEMU TCG
on the Mac, SSH forward 2223, bridge forward 8091). The panel was served by
`vite preview` from `http://localhost:4175` and driven by Chromium.

`evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/`: the twin bench with `--wait-for-f 900`. The bench never sent F.

- `runs.json` entry: rc 0, 39 of 39 checks, `"f_mode": "wait-for-f"`.
- The panel pressed with no token and with a wrong token (64 zeros): both
  403, "Refused: no token, or a wrong one."
- Then the F key with the bench token: 200, "Requested at virtual day
  25.534722. The aged copy's next start runs the fixed build." The bridge's
  log holds exactly one warpctl run in the whole bench, with the same words
  (`fkey.json` `bridge_swaps_at_end`).
- warpd recorded the swap at virtual day 25.534722, before the fault (also in
  its own slog2 order). The faulty run failed on virtual day 170.666667, SLM
  restarted the aged copy into `ventd-fixed`: `exe_sha256` prefix
  `874e24e4a154` before, `bef66bcd220d` after (the panel says so, and the
  bench checks it against ventd-fixed's hash). The fixed run reached its
  horizon: NO_FAILURE at virtual day 3,652, exit 0. Both aged runs ENDED on
  their own.
- The four planted refusals still ran: 403 each, with their reasons.
- Screenshots, for the film team (guest date hidden in all of them):
  `browser/press-ready.png` (token in, before the press), `browser/press.png`
  (the moment the bridge answered "Requested"), `browser/restart.png` (after
  the restart: the fixed build's hash and the fault card), and the reds
  `browser/red-no-token.png` and `browser/red-wrong-token.png`.

`evidence/fkey-panel/browser-checks-20261212T030722Z/`: needs no guest.

- `cors.json`, `host-bridges.json`: lnbridge built on the Mac from `fdecf43`
  (before the preflight) and from `d32e7ce`, each with a stand-in warpctl that
  prints warpd's recorded line and exits 0. Against the old bridge the
  browser dropped the POST after the preflight: "No answer from the bridge.",
  warpctl ran 0 times. Against the new one: 200, "Requested at virtual day
  6.300000" (the stand-in's fixed line), warpctl ran once. Screenshots
  `cors-before.png`, `cors-after.png`.
- `replay.json`: `/panel?source=replay`, F and Shift+F pressed: no F block,
  no button, 0 requests to `/swap-fixed`. Screenshot `replay-press.png`.

Not kept as evidence (in `.private/fkey-panel/`, gitignored): three earlier
green runs of the same bench (39 of 39 each). The first showed the guest's
date in its screenshots; the next two came before the review fixes below.

## Red and green

| Claim | Red | Green |
| --- | --- | --- |
| A browser can send F only after the bridge answers the preflight | `evidence/fkey-panel/browser-checks-20261212T030722Z/cors.json` before: POST dropped, warpctl 0 runs; `tests/host/test_lnbridge.py` preflight tests on the old source: 11 failures across the 13 SwapTest tests and their subtests, each a 400 where 204 or 403 was expected | `evidence/fkey-panel/browser-checks-20261212T030722Z/cors.json` after; the same tests pass; the live run's 200 |
| Only a page on this Mac, through the forward, gets a CORS answer | `SwapTest` preflights from other origins, `null`, no Origin, method GET, and from inside the guest: 403, no CORS header, warpctl never runs | `SwapTest` preflights from `127.0.0.1`/`localhost` pages: 204 naming the origin |
| The panel refuses a press without the right token | `evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/browser/answers.json`: no token 403, wrong token 403 (`red-*.png`) | the bench token: 200 |
| Replay has no F | `evidence/fkey-panel/browser-checks-20261212T030722Z/replay.json`: 0 blocks, 0 requests | the live panel shows the block (`press-ready.png`) |
| F from the panel runs the fixed build at the next start | without F the restart runs the faulty build again: `evidence/twin-bench/twin-nofkey-20261211T192416Z/` (unchanged) | `evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/`: 39 of 39 |
| The wait cannot drop a frame | `tests/host/test_bench.py` `PanelFTest`: both frame tests fail on the old reader (a frame lost) | they pass now |

Unit and browser tests: `web/site/tests/panel-fkey.test.ts` (the block is
hidden in replay, the key does nothing there, the token only in a header,
each answer's words, loopback-only bridge) and `web/site/e2e/site.e2e.ts`
"The F key" (a stand-in bridge with lnbridge's rules, Chromium and WebKit at
both widths: replay sends nothing; no token and wrong token refused; F
requested; the restart line; no answer when the preflight is not allowed).

## Reviews

Two Codex rounds (`gpt-6.3-astra`, read-only, on the lane diff). Round 1: 8
findings, all checked against the source and all real: the token could go
to a bridge on another machine (Setup accepts private addresses); the
browser could press F on another bench; a delayed answer for an old
connection allowed a double send; bench labels; a frame could be dropped
when the wait ended mid-frame; a regex-matched press did not wait for the
body; the readiness check and the press could use different bridges. Round 2
confirmed 4 fixed and found the rest of the bench and driver issues (the
deadline could still drop a frame; the browser could outlive its bench; the
driver read the port with a different parser than the bench; a failed log
pull read as "no warpctl run"). All fixed in `2ecfc20`, `de229f0`,
`3d96bd2`, `a4202f1`, `d32e7ce`. Round 2 found no product-code defect in the
panel or bridge fixes, so no third round was run (the review-round rule).

## Protocol text for docs/PANEL-PROTOCOL.md

This lane does not edit `docs/PANEL-PROTOCOL.md`. For the orchestrator to fold
in, after the claims-fix wording now on main:

1. Rename the section heading `## POST /swap-fixed (automatic bench request)`
   to `## POST /swap-fixed (the F key)`.
2. Replace the sentence "The public panel only reads the stream." with:

   > The public panel only reads the stream. A panel served from this Mac
   > (`localhost`, `127.0.0.1` or `[::1]`) on a live bench shows an F control:
   > a token field and a "Run the fixed build (F)" button, also pressed with
   > the F key. The operator pastes the token from `.private/bench/swap-token`;
   > the panel keeps it in `sessionStorage` only and sends it only in
   > `X-Swap-Token`, never in a URL. The bench can press F itself, or, with
   > `--wait-for-f SECONDS`, wait for this press and never send F.

3. Add this paragraph before "One request runs at a time":

   > Because the request carries a custom header, a browser first sends
   > `OPTIONS /swap-fixed` (a CORS preflight). The bridge answers 204 with
   > `Access-Control-Allow-Origin` naming the page's origin (never `*`),
   > `Access-Control-Allow-Methods: POST`, `Access-Control-Allow-Headers:
   > X-Swap-Token` and `Vary: Origin`, but only when the request comes
   > through the host's forward, its `Origin` is `http://127.0.0.1` or
   > `http://localhost` (any port), and `Access-Control-Request-Method` is
   > `POST`. Anything else gets 403 with no CORS header, and the browser never
   > sends the POST. A preflight carries no token and runs nothing.
   > `OPTIONS` on any other path is still 400.

4. After "after the restart, the aged twin frame's `exe_sha256` names the
   fixed build.", add:

   > The live panel shows the answer in words (requested at virtual day X;
   > refused, with the reason; already requested; no aged run open; no answer
   > from the bridge) and, after the restart, "Restarted on the fixed build.
   > SHA-256 prefix NEW, was OLD."

## Reproduce

```sh
python3 -I engine/build.py                     # at HEAD, for the bench
python3 -I tests/guest/fkey_panel.py checks    # no guest needed
python3 -I tests/guest/fkey_panel.py bench     # the ln guest up; ports 2223, 8091
```

`fkey_panel.py bench` builds the site, starts the bench with
`--wait-for-f 900`, and runs `e2e/fkey.live.ts` in Chromium against
`http://localhost:4175/panel`. The specs run only under
`playwright.live.config.ts`; CI's Playwright config matches `*.e2e.ts` only.
