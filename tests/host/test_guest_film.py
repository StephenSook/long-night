"""Check the take selector and panel fields without recording a film."""
import contextlib
import io
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "guest"))

import film_take_ln as film  # noqa: E402


class TakeTest(unittest.TestCase):
    def test_plan_selects_the_current_bench_by_default(self):
        with mock.patch.object(film, "ln_t6", return_value=0) as record, \
                mock.patch.dict(sys.modules, {"playwright.sync_api": None}):
            for flags in ([], ["--take", "ln-t6"]):
                self.assertEqual(film.main(["dist", "out", "--plan", "b", *flags]), 0)
                self.assertEqual(record.call_args.args[0].take, "ln-t6")
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as refused:
                film.main(["dist", "out", "--take", "ln-t1", "--plan", "a"])
            self.assertEqual(refused.exception.code, 2)

    def test_fault_card_fields_match_the_panel(self):
        panel = (ROOT / "web/site/panel.html").read_text()
        fields = set(re.findall(r"(?:shown|t)\('(fault-[^']+)'\)", film.PAGE_STATE))
        self.assertTrue({"fault-title", "fault-day", "fault-hash", "fault-press-row", "fault-press"} <= fields)
        self.assertFalse(fields - set(re.findall(r'id="([^"]+)"', panel)))
