"""tools/judging_probe.py against a local server that serves saved pages:
the right page on each route passes, a wrong page fails."""

import contextlib
import functools
import io
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from tools.judging_probe import IMAGE, PAGES, check_image, probe

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "web/site"
SOURCES = {"/": "index.html", "/panel": "panel.html", "/evidence": "evidence.html", "/judge": "judge.html"}


class CleanUrls(SimpleHTTPRequestHandler):
    """Serves /panel from panel.html, as web/site/vercel.json does with cleanUrls."""

    def translate_path(self, path):
        clean = path.split("?", 1)[0]
        if clean != "/" and "." not in clean.rsplit("/", 1)[-1]:
            path = clean + ".html"
        return super().translate_path(path)

    def log_message(self, *args):
        pass


class ShareImage(unittest.TestCase):
    def test_png_header_without_image_data_fails(self):
        png = (SITE / "public/art/og.png").read_bytes()
        with mock.patch("tools.judging_probe.fetch") as fetch, contextlib.redirect_stdout(io.StringIO()):
            fetch.return_value = (200, "image/png", png)
            self.assertTrue(check_image("https://example.org"))
            fetch.return_value = (200, "image/png", png[:24])
            self.assertFalse(check_image("https://example.org"))


class JudgingProbe(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for route, name in SOURCES.items():
            shutil.copyfile(SITE / name, self.root / name)
        (self.root / "art").mkdir()
        shutil.copyfile(SITE / "public/art/og.png", self.root / "art/og.png")
        handler = functools.partial(CleanUrls, directory=str(self.root))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def run_probe(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            passed = probe(self.base)
        return passed, out.getvalue()

    def test_the_routes_and_marks_match_the_site(self):
        self.assertEqual(set(PAGES), set(SOURCES))
        pages = {route: (SITE / name).read_text(encoding="utf-8") for route, name in SOURCES.items()}
        for route, marks in PAGES.items():
            for mark in marks:
                self.assertEqual(pages[route].count(mark), 1, f"{mark!r} once on {route}")
                for other, text in pages.items():
                    if other != route:
                        self.assertNotIn(mark, text, f"{mark!r} is not unique to {route}: also on {other}")

    def test_the_right_pages_pass(self):
        passed, out = self.run_probe()
        self.assertTrue(passed, out)
        self.assertIn("judging-probe: 5 of 5 checks passed", out)
        self.assertIn(f"PASS 200 {self.base}/panel: <title>Twin panel | Long Night</title>", out)
        self.assertIn(f"PASS 200 {self.base}{IMAGE}: PNG 1200x630", out)

    def test_the_cli_exit_code(self):
        green = subprocess.run([sys.executable, "-I", str(ROOT / "tools/judging_probe.py"), "--base", self.base],
                               capture_output=True, text=True)
        self.assertEqual(green.returncode, 0, green.stdout + green.stderr)
        shutil.copyfile(SITE / "index.html", self.root / "judge.html")
        red = subprocess.run([sys.executable, "-I", str(ROOT / "tools/judging_probe.py"), "--base", self.base],
                             capture_output=True, text=True)
        self.assertEqual(red.returncode, 1, red.stdout + red.stderr)

    def test_the_home_page_on_another_route_fails(self):
        shutil.copyfile(SITE / "index.html", self.root / "panel.html")
        passed, out = self.run_probe()
        self.assertFalse(passed)
        self.assertIn(f"FAIL 200 {self.base}/panel: missing", out)
        self.assertIn("judging-probe: 4 of 5 checks passed", out)

    def test_a_challenge_page_with_status_200_fails(self):
        (self.root / "evidence.html").write_text("<html><title>Just a moment...</title>Long Night</html>")
        passed, out = self.run_probe()
        self.assertFalse(passed)
        self.assertIn(f"FAIL 200 {self.base}/evidence: missing", out)

    def test_a_missing_page_fails(self):
        (self.root / "judge.html").unlink()
        passed, out = self.run_probe()
        self.assertFalse(passed)
        self.assertIn(f"FAIL 404 {self.base}/judge", out)

    def test_an_image_that_is_not_the_share_png_fails(self):
        (self.root / "art/og.png").write_text("<html>Not found</html>")
        passed, out = self.run_probe()
        self.assertFalse(passed)
        self.assertIn(f"{self.base}{IMAGE}: not a PNG", out)
        png = (SITE / "public/art/og.png").read_bytes()
        (self.root / "art/og.png").write_bytes(png[:16] + (640).to_bytes(4, "big") + png[20:])
        passed, out = self.run_probe()
        self.assertFalse(passed)
        self.assertIn("PNG is 640x630, expected 1200x630", out)

    def test_no_server_fails(self):
        self.server.shutdown()
        self.server.server_close()
        with mock.patch("tools.judging_probe.RETRY_PAUSE", 0):
            passed, out = self.run_probe()
        self.assertFalse(passed)
        self.assertIn("no answer", out)

    def fetch_with(self, *answers):
        """judging_probe.fetch when urlopen gives these answers in order. Returns the result and the call count."""
        from tools import judging_probe

        def error(code):
            return urllib.error.HTTPError("http://x", code, "", {}, io.BytesIO())

        with mock.patch("tools.judging_probe.RETRY_PAUSE", 0), contextlib.redirect_stdout(io.StringIO()):
            with mock.patch("urllib.request.urlopen", side_effect=[error(code) for code in answers]) as opened:
                return judging_probe.fetch("http://x")[0], opened.call_count

    def test_a_server_error_is_asked_again_and_a_lasting_one_fails(self):
        self.assertEqual(self.fetch_with(502, 404), (404, 2))
        self.assertEqual(self.fetch_with(503, 503, 503), (503, 3))

    def test_a_missing_page_is_not_asked_again(self):
        self.assertEqual(self.fetch_with(404), (404, 1))


if __name__ == "__main__":
    unittest.main()
