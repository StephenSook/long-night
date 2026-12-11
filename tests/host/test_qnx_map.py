import unittest

from web.site.scripts.qnx_map import OUTPUT, SOURCE, render


class QnxMapTest(unittest.TestCase):
    def test_site_map_matches_markdown(self):
        self.assertEqual(OUTPUT.read_bytes(), render(SOURCE.read_text(encoding="utf-8")),
                         "Run python3 -m web.site.scripts.qnx_map from the repository root.")
