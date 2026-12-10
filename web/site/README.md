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

Vite builds separate HTML entries for Home, Evidence and Judge guide. The
preview resolves `/`, `/evidence` and `/judge` directly. For Vercel, set the
project root to `web/site`. The Vercel config serves `dist` with clean URLs.
The verifier needs a secure browser context such as HTTPS or localhost for
WebCrypto.

## Evidence files

`public/evidence/manifest.json` lists the public logs, their source and
whether Home can replay them. To switch to guest evidence, add the guest
JSONL files and update the manifest. Use `qnx-guest` for guest logs whose
`guest_uname` starts with `QNX`. Use `reference-model` for model logs.
Set `replay` to true for the planted runs you want on Home, with one entry
per defect. Keep repeats and fixed cases on Evidence by setting it to false.

From the repository root, rebuild the original reference fixtures with
`python3 -m web.site.scripts.model_evidence`. This writes the model manifest,
the two model logs and the rule values used by the Python verifier.
Regenerating the fixtures restores the model manifest. For a scratch run,
pass `--output` with a separate directory.

Verify either log on its own with the command on its card. A browser PASS
covers a single log. The Python verifier also supports a counted set from
the QNX guest. See [the evidence format](../../docs/EVIDENCE-FORMAT.md).

## Replay controls

On a large viewport, scroll through the clock or press Play. On a phone,
use Play, the slider or the milestone buttons. Use the arrow keys on the
slider to step one virtual week. Home and End go to the start and end.
With reduced motion, Play shows the final reading and the same controls
step through the run without animation.

The codelab URL is a TODO. The SVG art was drawn for this site. The build
ships license notices for Lenis, GSAP and the self-hosted OFL fonts under
`dist/licenses`. GSAP uses its [Standard No Charge license](https://gsap.com/standard-license/).
