import re
import unittest
from pathlib import Path


LAB = Path(__file__).resolve().parents[2] / "docs" / "codelab"


class CodelabTest(unittest.TestCase):
    def test_source_blocks_are_byte_identical(self):
        article = (LAB / "keep-a-qnx-service-alive-with-slm.md").read_bytes()
        blocks = re.findall(
            rb"^Save this as `([a-z0-9.-]+)`\.[^\n]*\n{2,}```[a-z]+\n(.*?)^```$",
            article,
            re.MULTILINE | re.DOTALL,
        )
        names = ["heartbeatd.c", "reporterd.c", "slm.xml", "test-restart.sh"]
        self.assertCountEqual([name.decode("ascii") for name, _ in blocks], names)
        for name, contents in blocks:
            with self.subTest(file=name):
                self.assertEqual(contents, (LAB / "src" / name.decode("ascii")).read_bytes())
