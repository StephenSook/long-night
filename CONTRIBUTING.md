# Contributing

Long Night is a hackathon prototype. Our test program is not a medical device, and Long Night
does not replace the real long soak test.

**The repository is frozen while the QNX Global Hackathon is judged, until the winners are
announced.** Pull requests wait until then. Open an issue for a bug or an idea.

## Before you open a pull request

Run what CI runs, each on its own exit code, in a full `git clone` (some checks read the git
history). The host checks need no QNX:

```sh
python3 tools/check_repo.py
python3 tools/check_banned_api.py
python3 tools/check_trailers.py
python3 -m unittest discover -s tests/host -v
python3 tools/numbers.py --check
python3 tools/numbers.py --headlines
python3 -B -I tools/verify_evidence.py --prereg
```

The README's [Build and run](README.md#build-and-run) section lists the checks that recount the
committed runs. The site, in `web/site/` (Node 22.13 or later):

```sh
npm ci
npm run lint
npm run test
npm run build
```

QNX target builds and guest runs need QNX SDP 8.0. See [AGENTS.md](AGENTS.md).

## What a good change looks like

- One logical change per commit, with a message that says why. Stage named paths only. No AI
  attribution lines: `tools/check_trailers.py` checks the history.
- Never commit QNX SDP files, QNX binaries, boot or disk images, licence keys, credentials or
  kernel traces. `tools/check_repo.py` enforces this.
- A number appears in a README, page or film only if `tools/verify_evidence.py` recomputes it
  from a committed log.
- Results are about our own software: no timing or performance claims about QNX components.
- Planted defects are labelled planted wherever they are shown.
