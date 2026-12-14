"""docs/QNX-MAP.md: every WIRED row links a commit and a tracked, non-empty evidence log,
and the site's generated map (web/site/src/qnx-map.json) matches the markdown."""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from web.site.scripts.qnx_map import HEADER, OUTPUT, SOURCE, render

ROOT = Path(__file__).resolve().parents[2]
LINK = re.compile(r"\]\(([^)\s]+)\)")


def rows(text):
    cards = json.loads(render(text))
    lines = text.splitlines()
    first = next(i for i, line in enumerate(lines) if HEADER.fullmatch(line)) + 2
    for i, card in enumerate(cards, first):
        # The site omits the evidence column from the rendered card.
        evidence = re.split(r"(?<!\\)\|", lines[i][1:-1])[-1]
        yield card["name"], card["status"], evidence


def tracked(root):
    out = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True).stdout
    return {f for f in out.decode().split("\0") if f}


def problems(map_path, root):
    """Why each WIRED row is not backed by a tracked, non-empty evidence file."""
    found, files = [], tracked(root)
    wired = 0
    for feature, status, cell in rows(map_path.read_text(encoding="utf-8")):
        if status != "WIRED":
            continue
        wired += 1
        links = LINK.findall(cell)
        commits = [u for u in links if re.search(r"/commit/[0-9a-f]{7,40}$", u)]
        logs = [(map_path.parent / u).resolve() for u in links if not u.startswith("http")]
        logs = [p for p in logs if p.is_relative_to(root.resolve() / "evidence") or "/evidence/" in p.as_posix()]
        name = feature[:40]
        if not commits:
            found.append(f"{name}: no commit link")
        if not logs:
            found.append(f"{name}: no evidence log link")
        for path in logs:
            rel = path.relative_to(root.resolve()).as_posix() if path.is_relative_to(root.resolve()) else str(path)
            if rel not in files:
                found.append(f"{name}: {rel} is not tracked")
            elif path.stat().st_size == 0:
                found.append(f"{name}: {rel} is empty")
    return found, wired


class QnxMapTest(unittest.TestCase):
    def test_escaped_bar_in_a_wired_row_does_not_hide_missing_evidence(self):
        text = ("| QNX feature | Use | What the engineer sees | Status | Commit and log |\n"
                "| --- | --- | --- | --- | --- |\n"
                "| example | command | left \\| right | WIRED | missing |\n")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "map.md"
            path.write_text(text, encoding="utf-8")
            found, wired = problems(path, ROOT)
        self.assertEqual(wired, len(json.loads(render(text))))
        self.assertIn("example: no evidence log link", found)

    def test_every_wired_row_has_a_tracked_nonempty_log(self):
        found, wired = problems(ROOT / "docs/QNX-MAP.md", ROOT)
        self.assertGreater(wired, 0, "no WIRED rows read; the table format may have changed")
        self.assertEqual(wired, sum(card["status"] == "WIRED" for card in json.loads(OUTPUT.read_bytes())))
        self.assertEqual(found, [])

    def test_the_check_catches_an_untracked_or_missing_log(self):
        text = (ROOT / "docs/QNX-MAP.md").read_text(encoding="utf-8")
        fake = ROOT / "docs" / ".qnx-map-fixture.md"
        broken = text.replace("](../evidence/", "](../evidence/not-there-", 1)
        self.assertNotEqual(broken, text)
        fake.write_text(broken, encoding="utf-8")
        try:
            found, _ = problems(fake, ROOT)
        finally:
            fake.unlink()
        self.assertEqual(len(found), 1, found)
        self.assertIn("not tracked", found[0])

    def test_logs_in_evidence_are_not_gitignored(self):
        result = subprocess.run(["git", "check-ignore", "-q", "--no-index", "evidence/serial/boot.log"],
                                cwd=ROOT, capture_output=True)
        self.assertEqual(result.returncode, 1, "evidence/**/*.log is gitignored")


class SiteMapTest(unittest.TestCase):
    def test_site_map_matches_markdown(self):
        self.assertEqual(OUTPUT.read_bytes(), render(SOURCE.read_text(encoding="utf-8")),
                         "Run python3 -m web.site.scripts.qnx_map from the repository root.")


if __name__ == "__main__":
    unittest.main()
