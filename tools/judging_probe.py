#!/usr/bin/env python3
"""Check that the judged site serves the right page on each route.

A route passes only when it answers 200 and its body carries the strings that
belong to that page alone (its <title> and its main heading). A host that
answers every path with the home page, a login wall or a challenge page with
status 200 therefore fails. The share image must be a PNG of 1200 by 630.

Run by .github/workflows/judging-probe.yml. Standard library only.
"""

from __future__ import annotations

import argparse
import struct
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# Routes from web/site/vite.config.ts. web/site/vercel.json serves them without .html.
PAGES: dict[str, tuple[str, ...]] = {
    "/": ("<title>Long Night | See the day it breaks</title>", 'id="headline"'),
    "/panel": ("<title>Twin panel | Long Night</title>", "<h1>Twin panel"),
    "/evidence": ("<title>Evidence | Long Night</title>", 'id="evidence-heading"'),
    "/judge": ("<title>Judge guide | Long Night</title>", 'id="judge-heading"'),
}
IMAGE = "/art/og.png"
IMAGE_SIZE = (1200, 630)
PNG = b"\x89PNG\r\n\x1a\n"
RETRY_PAUSE = 5  # seconds before the first retry, four times that before the second


def fetch(url: str, attempts: int = 3) -> tuple[int, str, bytes]:
    """Status, content type and body. Retries after a transport error or a 5xx, never after a wrong page or a 404."""
    request = urllib.request.Request(url, headers={"User-Agent": "long-night-judging-probe"})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, response.headers.get("Content-Type", ""), response.read()
        except urllib.error.HTTPError as error:
            with error:
                if error.code < 500 or attempt + 1 == attempts:
                    return error.code, error.headers.get("Content-Type", ""), b""
            print(f"retry {url}: HTTP {error.code}")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            if attempt + 1 == attempts:
                raise
            print(f"retry {url}: {error}")
        time.sleep(RETRY_PAUSE * 4**attempt)
    raise AssertionError("unreachable")


def check_page(base: str, route: str, marks: tuple[str, ...]) -> bool:
    url = base + route
    try:
        status, _, body = fetch(url)
    except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
        print(f"FAIL {url}: no answer ({error})")
        return False
    text = body.decode("utf-8", errors="replace")
    missing = [mark for mark in marks if mark not in text]
    if status != 200 or missing:
        print(f"FAIL {status} {url}: missing {missing}" if missing else f"FAIL {status} {url}")
        return False
    print(f"PASS {status} {url}: {marks[0]}")
    return True


def check_image(base: str) -> bool:
    url = base + IMAGE
    try:
        status, kind, body = fetch(url)
    except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
        print(f"FAIL {url}: no answer ({error})")
        return False
    if status != 200 or not kind.startswith("image/png") or not body.startswith(PNG) or len(body) < 24:
        print(f"FAIL {status} {url}: not a PNG ({kind or 'no type'}, {len(body)} bytes)")
        return False
    size = struct.unpack(">II", body[16:24])
    if size != IMAGE_SIZE:
        print(f"FAIL {status} {url}: PNG is {size[0]}x{size[1]}, expected {IMAGE_SIZE[0]}x{IMAGE_SIZE[1]}")
        return False
    expected = Path(__file__).resolve().parents[1] / "web/site/public" / IMAGE.lstrip("/")
    if body != expected.read_bytes():
        print(f"FAIL {status} {url}: PNG does not match the repository image")
        return False
    print(f"PASS {status} {url}: PNG {size[0]}x{size[1]}, {len(body)} bytes")
    return True


def probe(base: str) -> bool:
    base = base.rstrip("/")
    results = [check_page(base, route, marks) for route, marks in PAGES.items()]
    results.append(check_image(base))
    passed = all(results)
    print(f"judging-probe: {sum(results)} of {len(results)} checks passed")
    return passed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="site to check, for example https://long-night-web.vercel.app")
    args = parser.parse_args()
    return 0 if probe(args.base) else 1


if __name__ == "__main__":
    sys.exit(main())
