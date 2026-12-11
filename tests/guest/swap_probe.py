#!/usr/bin/env python3
"""POST /swap-fixed from inside the guest, for tests/guest/bench.py's planted reds.

    python3 -I swap_probe.py --url URL [--token-file PATH]

Sends the F key's request to URL, with the token read from PATH if given (the
token is never on a command line), and prints one line: "swap-status N [reason]"
(the HTTP status and, for a refusal, the bridge's reason) or
"swap-status error ...". Test helper, prototype.
"""
import argparse
import json
import urllib.error
import urllib.request


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--token-file")
    args = ap.parse_args()
    headers = {}
    if args.token_file:
        with open(args.token_file) as f:
            headers["X-Swap-Token"] = f.read().strip()
    req = urllib.request.Request(args.url, data=b"", method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            status = str(r.status)
    except urllib.error.HTTPError as e:
        try:
            reason = json.loads(e.read()).get("error") or ""
        except ValueError:
            reason = ""
        status = f"{e.code} {reason}".rstrip()
    except OSError as e:
        status = f"error {e}"
    print(f"swap-status {status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
