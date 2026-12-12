# CX-LN-OPS

## Changes

- `.github/workflows/judging-probe.yml` checks the site daily at 13:41 UTC. It looks for "Long Night" on the home page. It retires after 2027-01-30.
- `web/site/vite.config.ts` lists four pages. They use `/`, `/panel`, `/evidence` and `/judge` under `web/site/vercel.json`. The codelab is on GitHub.
- `.github/workflows/ci.yml` sets Python 3.12 for `host-python`. All six checks in `README.md` and `JUDGES.md` already had separate steps. I kept their `-B -I` flags.
- `.python-version` specifies Python 3.12. The README's host line already names the tested versions (3.11, 3.12 and 3.14), so it is unchanged.
- `SECURITY.md` lists the scope and how to report a problem.

## Local checks

I ran these commands from the repository root with Python 3.12.5.
The last two evidence commands also check the forms without `-I` from the brief.

```sh
export PATH="/Library/Frameworks/Python.framework/Versions/3.12/bin:$PATH"
```

| Command | Exit |
| --- | ---: |
| `python3 --version` | 0 |
| `python3 tools/check_repo.py` | 0 |
| `python3 tools/check_banned_api.py` | 0 |
| `python3 tools/check_trailers.py` | 0 |
| `python3 -m unittest discover -s tests/host -v` | 1 |
| `python3 tools/numbers.py --check` | 0 |
| `python3 -B -I tools/verify_evidence.py --counted --runs evidence/counted-3/runs.json evidence/counted-3/*/*.jsonl` | 0 |
| `python3 -B -I tools/verify_evidence.py --counted-mp evidence/counted-mp/runs.json` | 0 |
| `python3 -B -I tools/verify_evidence.py --forecast evidence/forecast-on-target/runs.json` | 0 |
| `python3 -B -I tools/verify_evidence.py --coverage docs/coverage.json` | 0 |
| `python3 -B -I tools/verify_realprog.py` | 0 |
| `python3 -B -I tools/verify_evidence.py --prereg` | 0 |
| `python3 -B tools/verify_evidence.py --counted --runs evidence/counted-3/runs.json evidence/counted-3/*/*.jsonl` | 0 |
| `python3 -B tools/verify_evidence.py --prereg` | 0 |
| `python3 -c "import yaml,sys;[yaml.safe_load(open(f)) for f in sys.argv[1:]]" .github/workflows/ci.yml .github/workflows/judging-probe.yml` | 0 |
| `git diff --check` | 0 |

The host suite ran 287 tests. All 37 errors came from the sandbox blocking
`s.bind(("127.0.0.1", 0))` in `tests/host/test_lnbridge.py:39`.
Two tests skipped. One needs loopback access. The other needs `LONGNIGHT_SLOW_TESTS=1`.

## Local probe check

The command below exited 0. It ran the workflow script with a simulated date and HTTP responses.
A valid page returned exit 0. A missing name and a wrong URL each returned exit 1.
The script retired with exit 0 on 2027-01-31.

CANNOT VERIFY the live site or GitHub Actions runs from this local check.

Outside the sandbox, the same day (2026-12-11): all four pages returned 200 and contained "Long Night", and the host suite ran 287 tests, OK (2 skipped).

```sh
python3 - <<'PY'
import os, subprocess, yaml
step = yaml.safe_load(open(".github/workflows/judging-probe.yml"))["jobs"]["probe"]["steps"][0]
stub = """
date() { echo "$DAY"
}
curl() {
  if [[ "$BASE" == https://wrong.invalid ]]
  then echo 404
  elif [[ "$*" == *http_code* ]]
  then echo 200
  else echo "$BODY"
  fi
}
"""
for day, host, body, expected in [
    ("20270130", "site", "Long Night", 0),
    ("20270115", "site", "Missing", 1),
    ("20270129", "wrong", "Long Night", 1),
    ("20270131", "wrong", "Missing", 0),
]:
    env = dict(os.environ, **step["env"], DAY=day, BODY=body)
    env["BASE"] = f"https://{host}.invalid"
    result = subprocess.run(["bash", "-e", "-c", stub + step["run"]], env=env, capture_output=True, text=True)
    print(day, result.returncode, result.stdout)
    assert result.returncode == expected
    assert ("Retired" in result.stdout) == (day == "20270131")
PY
```
