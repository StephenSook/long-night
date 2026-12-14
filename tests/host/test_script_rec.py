"""tools/script_rec.py: reading a macOS `script -r` recording for a film take."""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# By path, never by putting tools/ on sys.path: tools/numbers.py would shadow
# the standard library's numbers module (decimal then fails to import, and
# Pillow can no longer save a PNG).
_spec = importlib.util.spec_from_file_location("script_rec", ROOT / "tools" / "script_rec.py")
SR = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(SR)


def rec(*records: tuple[float, str, bytes]) -> bytes:
    out = b""
    for t, d, data in records:
        sec, usec = int(t), round((t - int(t)) * 1e6)
        out += SR.HDR.pack(len(data), sec, usec, ord(d)) + data
    return out


class ParseTest(unittest.TestCase):
    def test_times_are_relative_to_the_start_record(self):
        data = rec((1000.25, "s", b""), (1001.0, "o", b"hi\r\n"), (1003.5, "e", b""))
        self.assertEqual(SR.parse(data), [(0.0, "s", b""), (0.75, "o", b"hi\r\n"), (3.25, "e", b"")])

    def test_a_real_macos_header_layout(self):
        # Bytes as macOS script(1) wrote them: length, seconds, microseconds, direction.
        raw = bytes.fromhex("0000000000000000" "cda41b6b00000000" "9dc90300" "73000000"
                            "0400000000000000" "cda41b6b00000000" "4bcc0300" "6f000000" "6869" "0d0a"
                            "0000000000000000" "cda41b6b00000000" "e4d60300" "65000000")
        recs = SR.parse(raw)
        self.assertEqual([d for _, d, _ in recs], ["s", "o", "e"])
        self.assertEqual(recs[1][2], b"hi\r\n")

    def test_truncation_and_missing_ends_are_refused(self):
        good = rec((1.0, "s", b""), (2.0, "o", b"abc"), (3.0, "e", b""))
        with self.assertRaises(ValueError):
            SR.parse(good[:-5])
        with self.assertRaises(ValueError):
            SR.parse(rec((1.0, "s", b""), (2.0, "o", b"abc")))
        with self.assertRaises(ValueError):
            SR.parse(rec((2.0, "o", b"abc"), (3.0, "e", b"")))
        with self.assertRaises(ValueError):
            SR.parse(b"")

    def test_time_going_backwards_is_refused(self):
        with self.assertRaises(ValueError):
            SR.parse(rec((5.0, "s", b""), (4.0, "o", b"x"), (6.0, "e", b"")))


class TextTest(unittest.TestCase):
    def test_characters_and_escapes_can_span_output_records(self):
        data = "x\té\x1b[31mred\x1b[0m\x1b(B".encode()
        for i in range(1, len(data)):
            with self.subTest(split=i):
                screen = SR.Screen()
                screen.feed(data[:i])
                screen.feed(data[i:])
                self.assertEqual(screen.lines, ["x       éred"])

    def test_partial_output_waits_for_the_next_record(self):
        screen = SR.Screen()
        for byte in "é\x1b[31m".encode():
            screen.feed(bytes([byte]))
            self.assertIn(screen.lines, ([""], ["é"]))
        self.assertEqual(screen.lines, ["é"])

    def test_terminal_controls(self):
        recs = SR.parse(rec((0.0, "s", b""), (0.1, "o", b"ab\x1b[1mc\x1b[0m\r\n"),
                            (0.2, "o", b"xyz\rQ\r\n"), (0.3, "o", b"12\b3\r\n"), (0.4, "e", b"")))
        self.assertEqual(SR.text(recs), "abc\nQyz\n13\n")

    def test_input_records_are_not_output(self):
        recs = SR.parse(rec((0.0, "s", b""), (0.1, "i", b"typed"), (0.2, "o", b"shown\r\n"), (0.3, "e", b"")))
        self.assertEqual(SR.text(recs), "shown\n")

    def test_states_follow_the_output_records(self):
        recs = SR.parse(rec((0.0, "s", b""), (0.5, "o", b"one\r\n"), (1.5, "o", b"two\r\n"), (2.0, "e", b"")))
        states = SR.states(recs)
        self.assertEqual([t for t, _ in states], [0.0, 0.5, 1.5])
        self.assertEqual(states[0][1], [""])
        self.assertEqual(states[-1][1], ["one", "two", ""])


class PlanTest(unittest.TestCase):
    def test_each_state_lasts_until_the_next_and_the_last_holds(self):
        recs = SR.parse(rec((0.0, "s", b""), (0.5, "o", b"one\r\n"), (1.5, "o", b"two\r\n"), (2.0, "e", b"")))
        plan = SR.plan(recs, hold=3.0)
        self.assertEqual([round(d, 6) for _, d in plan], [0.5, 1.0, 3.5])

    def test_wrapping_keeps_every_character(self):
        self.assertEqual(SR.wrap("abcdefg", 3), ["abc", "def", "g"])
        self.assertEqual(SR.wrap("", 3), [""])


class TakeScriptTest(unittest.TestCase):
    def test_tools_is_never_put_on_sys_path(self):
        # The first LN-T3 run failed this way: with tools/ first on sys.path,
        # `import numbers` found tools/numbers.py and Pillow lost its PNG writer.
        src = (ROOT / "tests" / "guest" / "film_take_ln.py").read_text()
        self.assertNotIn('ROOT / "tools"))', src)
        self.assertIn('spec_from_file_location("script_rec"', src)


if __name__ == "__main__":
    unittest.main()
