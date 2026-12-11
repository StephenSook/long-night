import itertools
import re
import subprocess
import sys
import unittest
from pathlib import Path

from host.refmodel import DAY_NS, HOUR_NS, SplitMix64, events, failure_vns

ROOT = Path(__file__).resolve().parents[2]


class ScenariosTest(unittest.TestCase):
    def test_documented_splitmix_vectors(self):
        doc = (ROOT / "docs/SCENARIOS.md").read_text()
        vectors = re.findall(r"^seed (\d+)\n([\da-f ]+)\n([\da-f ]+)$", doc, re.MULTILINE)
        self.assertEqual([int(seed) for seed, _, _ in vectors], [0, 1, 2**64 - 1])
        for seed, first, last in vectors:
            with self.subTest(seed=seed):
                rng = SplitMix64(int(seed))
                self.assertEqual([f"{rng.draw():016x}" for _ in range(10)],
                                 (first + " " + last).split())

    def test_quiet_adds_one_alarm_each_hour_and_fails_when_full(self):
        records = list(events("ward-quiet"))
        occupancy = [event for event in records if event["kind"] == "table_used"]
        self.assertEqual(len(occupancy), 4097)
        for hour, event in enumerate(occupancy):
            self.assertEqual((event["vns"], event["detail"]["used"]), (hour * HOUR_NS, hour))
        self.assertEqual(sum(e["kind"] == "alarm_add" for e in records), 4096)
        self.assertFalse(any(e["kind"] == "alarm_free" for e in records))
        self.assertEqual(records[-1]["kind"], "fail")
        self.assertEqual(failure_vns("ward-quiet"), 14_745_600_000_000_000)

    def test_wrap_boundary(self):
        records = list(events("wrap"))
        self.assertEqual([e["detail"]["tick"] for e in records[:-1]],
                         [0, 2**31 - 1, -(2**31)])
        self.assertEqual(records[-1]["detail"], {"reason": "wrap"})
        self.assertEqual(failure_vns("wrap"), 21_474_836_480_000_000)

    def test_fixed_reuses_alarm_slots_through_horizon(self):
        records = events("fixed")
        window = list(itertools.islice(records, 4))
        self.assertEqual([event["kind"] for event in window],
                         ["table_used", "alarm_add", "alarm_free", "table_used"])
        self.assertEqual(window[1]["detail"], window[2]["detail"])
        for last in records:
            self.assertNotEqual(last["kind"], "fail")
        self.assertEqual(last["vns"], 3652 * DAY_NS)
        self.assertEqual(last["detail"]["used"], 0)

    def test_seeded_adds_then_frees_the_same_alarm_after_twelve_hours(self):
        records = list(events("ward-seeded", 10_000))
        self.assertEqual(records, list(events("ward-seeded", 10_000)))
        self.assertNotEqual(records, list(events("ward-seeded", 10_001)))
        live = {}
        saw_expiry = False
        for seq, event in enumerate(records):
            self.assertEqual(event["seq"], seq)
            kind, detail = event["kind"], event["detail"]
            if kind == "alarm_add":
                live[detail["id"]] = event["vns"]
            elif kind == "alarm_free":
                saw_expiry = True
                self.assertTrue(detail["transient"])
                self.assertEqual(event["vns"] - live.pop(detail["id"]), 12 * HOUR_NS)
            elif kind == "table_used":
                self.assertEqual(detail["used"], len(live))
        self.assertTrue(saw_expiry)
        self.assertEqual((records[-1]["kind"], len(live)), ("fail", 4096))

    def test_cli_failure_day(self):
        command = [sys.executable, str(ROOT / "host/refmodel.py"), "wrap"]
        result = subprocess.run(command, capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), "248.551348")

    def test_reject_invalid_seed(self):
        for value in (-1, True, 2**64):
            with self.subTest(value=value), self.assertRaises(ValueError):
                failure_vns("ward-seeded", value)
