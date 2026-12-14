"""The bench's teardown marker: an aged run the bench stopped is never a result.

tests/guest/bench.py stops SLM at the end of every bench, and with it the aged
copy's last warpd run. That run's footer can say NO_FAILURE at whatever
virtual day it had reached. The bench writes teardown.txt naming each aged run
ENDED (warpd ended it on its own) or STOPPED BY BENCH, and runs.json carries
the same list, so the panel, the README and any summary can tell them apart.
"""
import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "guest"))

from bench import (ENDED, FORCED, PLACEMENT_FIXED, STOPPED_BY_BENCH, Stream, bench_lock,  # noqa: E402
                   answer_from_log, bridge_swaps, classify_aged_runs, dirty_bench_files, merge_slog2,
                   placement_problems, repair_none, slog2_public, swapped_before_fault, teardown_text)
from bench import main as bench_main  # noqa: E402

BENCH = ROOT / "evidence" / "bench"


class ClassifyTest(unittest.TestCase):
    def test_a_run_with_an_exit_line_ended_on_its_own(self):
        runs = ["bench-aged-1-X", "bench-aged-2-Y"]
        exits = "warpd run 1 exit 0\nventd-aged pid 7 exit 3\nwarpd run 2 stopped by bench\n"
        self.assertEqual(classify_aged_runs(runs, exits),
                         [("bench-aged-1-X", ENDED), ("bench-aged-2-Y", STOPPED_BY_BENCH)])

    def test_a_run_with_no_line_is_treated_as_stopped(self):
        # Nothing says it ended on its own, so it is not a result.
        self.assertEqual(classify_aged_runs(["bench-aged-1-X", "bench-aged-2-Y"], "warpd run 1 exit 0\n"),
                         [("bench-aged-1-X", ENDED), ("bench-aged-2-Y", STOPPED_BY_BENCH)])

    def test_a_stopped_line_wins_over_an_exit_line(self):
        exits = "warpd run 2 exit 0\nwarpd run 2 stopped by bench\n"
        self.assertEqual(classify_aged_runs(["bench-aged-2-Y"], exits), [("bench-aged-2-Y", STOPPED_BY_BENCH)])

    def test_the_run_number_comes_from_the_run_id(self):
        # Run 12 must not match an exit line for run 1 or run 2.
        exits = "warpd run 1 exit 0\nwarpd run 2 exit 0\n"
        self.assertEqual(classify_aged_runs(["bench-aged-12-Z"], exits), [("bench-aged-12-Z", STOPPED_BY_BENCH)])
        with self.assertRaises(ValueError):
            classify_aged_runs(["not-an-aged-run"], exits)

    def test_a_warpd_exit_other_than_zero_is_not_a_result(self):
        self.assertEqual(classify_aged_runs(["bench-aged-1-X"], "warpd run 1 exit 143\n"),
                         [("bench-aged-1-X", FORCED)])

    def test_a_forced_stop_is_not_a_result(self):
        runs = ["bench-aged-1-X"]
        self.assertEqual(classify_aged_runs(runs, "warpd run 1 forced stop\n"), [("bench-aged-1-X", FORCED)])
        self.assertIn("FORCED STOP", teardown_text([("bench-aged-1-X", FORCED)]))

    def test_teardown_text_says_a_stopped_footer_is_not_a_result(self):
        text = teardown_text([("bench-aged-1-X", ENDED), ("bench-aged-2-Y", STOPPED_BY_BENCH)])
        lines = text.splitlines()
        self.assertTrue(lines[0].startswith("bench-aged-1-X: ENDED."))
        self.assertTrue(lines[1].startswith("bench-aged-2-Y: STOPPED BY BENCH."))
        self.assertIn("its NO_FAILURE footer is not a result", lines[1])


class PlacementTest(unittest.TestCase):
    # pidin's report as the bench writes it: "pid args", pidin's row, runmask.
    GOOD = """12509212 lnwatch --beat /tmp/ln-bench/lnwatch.beat --prio 50 --runmask 1
12509212   1 tmp/ln-bench/bin/lnwatch      50f RECEIVE        1
Runmask     : 0x00000001

12509214 ventd --defect table --period-ms 100 --breath-shm /ln-breath-rt
12509214   1 tmp/ln-bench/bin/ventd        45f NANOSLEEP
Runmask     : 0x00000002

12509215 lnbridge --bench /tmp/ln-bench --port 8080 --prio 35 --runmask 4
12509215   1 tmp/ln-bench/bin/lnbridge     35f SIGWAITINFO
Runmask     : 0x00000004

12689430 /bin/sh start-aged.sh
12689430   1 bin/sh                        10r SIGSUSPEND
Runmask     : 0x0000000f

12750874 warpd --runmask 8 --prio 30 --log /tmp/ln-bench/x.jsonl --header /tmp/ln-bench/x.hdr --exit-when-empty
12750874   1 tmp/ln-bench/bin/warpd        30f RUNNING        1
Runmask     : 0x00000008

12754976 ventd --defect table --period-ms 60000 --breath-shm /ln-breath-aged
12754976   1 tmp/ln-bench/bin/ventd        10r RUNNING        12750874
Runmask     : 0x00000008
"""

    def test_the_planned_placement_passes(self):
        self.assertEqual(placement_problems(self.GOOD), [])

    def test_a_wrong_priority_or_runmask_is_reported(self):
        wrong_prio = self.GOOD.replace("tmp/ln-bench/bin/ventd        45f", "tmp/ln-bench/bin/ventd        44f", 1)
        self.assertEqual(len(placement_problems(wrong_prio)), 1, placement_problems(wrong_prio))
        wrong_mask = self.GOOD.replace("Runmask     : 0x00000004", "Runmask     : 0x0000000f", 1)
        self.assertIn("lnbridge", " ".join(placement_problems(wrong_mask)))

    def test_a_missing_program_is_reported(self):
        without = "\n\n".join(b for b in self.GOOD.split("\n\n") if "lnwatch" not in b)
        self.assertIn("lnwatch", " ".join(placement_problems(without)))

    def test_a_row_for_another_pid_or_program_is_reported(self):
        other_pid = self.GOOD.replace("12509212   1 tmp/ln-bench/bin/lnwatch", "99999   1 tmp/ln-bench/bin/lnwatch", 1)
        self.assertIn("lnwatch", " ".join(placement_problems(other_pid)))
        other_exe = self.GOOD.replace("12509212   1 tmp/ln-bench/bin/lnwatch", "12509212   1 tmp/ln-bench/bin/sleep  ", 1)
        self.assertIn("lnwatch", " ".join(placement_problems(other_exe)))

    def test_a_block_with_a_repeated_field_is_reported(self):
        blocks = self.GOOD.split("\n\n")
        blocks[0] += "\nRunmask     : 0x0000000f"
        self.assertIn("lnwatch", " ".join(placement_problems("\n\n".join(blocks))))

    def test_one_pid_named_for_two_programs_is_reported(self):
        same = self.GOOD.replace("12754976", "12509214")  # the aged ventd given the real-time ventd's pid
        self.assertTrue(placement_problems(same), "two programs with one pid passed")

    def test_a_duplicate_block_is_reported(self):
        wrong_first = self.GOOD.split("\n\n")[0].replace("50f", "10f") + "\n\n" + self.GOOD
        self.assertIn("lnwatch", " ".join(placement_problems(wrong_first)))


class FixedPlacementTest(unittest.TestCase):
    def test_after_the_f_key_the_aged_copy_runs_ventd_fixed(self):
        fixed = PlacementTest.GOOD.replace(
            "12754976 ventd --defect table --period-ms 60000 --breath-shm /ln-breath-aged\n"
            "12754976   1 tmp/ln-bench/bin/ventd       ",
            "12754976 ventd-fixed --defect table --period-ms 60000 --breath-shm /ln-breath-aged\n"
            "12754976   1 tmp/ln-bench/bin/ventd-fixed ")
        self.assertEqual(placement_problems(fixed, PLACEMENT_FIXED), [])
        self.assertTrue(placement_problems(PlacementTest.GOOD, PLACEMENT_FIXED))


class Slog2Test(unittest.TestCase):
    RAW = ("Dec 11 18:25:03.101                   warpd.3244064               events*     0  ready: /dev/warp up\n"
           "Dec 11 18:25:19.007                   warpd.3244064               events      0  run ended: FAIL\n")

    def test_the_public_lines_keep_the_set_and_message_and_drop_the_time(self):
        text, dropped = slog2_public(self.RAW + "a line of another shape\n")
        self.assertEqual(text, "warpd.3244064 ready: /dev/warp up\nwarpd.3244064 run ended: FAIL\n")
        self.assertEqual(dropped, 1)
        self.assertNotRegex(text, r"\d\d:\d\d:\d\d")

    def test_a_line_only_the_first_read_saw_is_kept(self):
        later = "Dec 11 18:26:00.000                   warpd.3424287               events      0  ready\n"
        merged = merge_slog2(self.RAW, later).splitlines()
        self.assertEqual(len(merged), 3)
        self.assertEqual(merge_slog2(self.RAW, self.RAW + later).splitlines(), merged)


class RepairNoneTest(unittest.TestCase):
    def test_only_the_named_component_loses_its_restart(self):
        config = (ROOT / "config" / "slm" / "longnight.xml").read_bytes()
        red = repair_none(config, "lnwatch").decode()
        self.assertEqual(red.count("<SLM:repair>none</SLM:repair>"), 1)
        start = red.index('<SLM:component name="lnwatch">')
        self.assertIn("<SLM:repair>none</SLM:repair>", red[start:red.index("</SLM:component>", start)])


class FailFastTest(unittest.TestCase):
    def test_an_aged_launch_failure_ends_the_wait_at_once(self):
        # The stream keeps sending heartbeats, so only the abort check can end a
        # wait for an aged copy that will never come.
        class Heartbeats:
            def readline(self):
                time.sleep(0.01)
                return b"event: heartbeat\n" if int(time.monotonic() * 100) % 2 else b"\n"

        stream = Stream.__new__(Stream)
        stream.resp, stream.frames, stream.aborted, stream.broken = Heartbeats(), [], False, False
        start = time.monotonic()
        self.assertFalse(stream.until(lambda frames: False, 30, abort=lambda: True, every=0.2))
        self.assertTrue(stream.aborted)
        self.assertLess(time.monotonic() - start, 5)


class SilenceTest(unittest.TestCase):
    def test_a_second_read_timeout_does_not_crash_the_bench(self):
        # After one timeout an HTTP response cannot be read again; the reader
        # must stop and report, not raise.
        class TimedOut:
            calls = 0

            def readline(self):
                TimedOut.calls += 1
                if TimedOut.calls == 1:
                    raise TimeoutError("timed out")
                raise OSError("cannot read from timed out object")

        stream = Stream.__new__(Stream)
        stream.resp, stream.frames, stream.aborted, stream.silences = TimedOut(), [], False, 0
        stream.broken = False
        self.assertFalse(stream.until(lambda frames: False, 5))
        self.assertEqual(stream.silences, 1)
        self.assertFalse(stream.until(lambda frames: False, 5))  # a later wait returns at once
        self.assertEqual(TimedOut.calls, 1)


class LockTest(unittest.TestCase):
    def test_a_second_bench_cannot_start_while_one_holds_the_lock(self):
        with bench_lock():
            with self.assertRaises(SystemExit):
                with bench_lock():
                    pass


class CleanTreeTest(unittest.TestCase):
    def test_the_bench_inputs_are_checked_for_uncommitted_changes(self):
        name = "config/slm/longnight.xml"
        with tempfile.TemporaryDirectory() as tmp, patch("bench.ROOT", Path(tmp)):
            target = Path(tmp) / name
            target.parent.mkdir(parents=True)
            target.write_bytes((ROOT / name).read_bytes())
            subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
            subprocess.run(["git", "add", "--", name], cwd=tmp, check=True)
            subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                            "commit", "--no-gpg-sign", "-qm", "Track bench input"], cwd=tmp, check=True)
            self.assertEqual(dirty_bench_files(), [])
            target.write_text(target.read_text() + "\n")
            self.assertEqual(dirty_bench_files(), [name])


class CommittedBenchTest(unittest.TestCase):
    def marks(self, folder: Path) -> dict[str, str]:
        text = (folder / "teardown.txt").read_text()
        return dict(re.findall(r"^(bench-aged-\d+-\S+): (ENDED|STOPPED BY BENCH)\.", text, re.M))

    def test_every_bench_marks_each_aged_run(self):
        folders = sorted(p for p in BENCH.iterdir() if p.is_dir())
        self.assertGreater(len(folders), 0)
        for folder in folders:
            with self.subTest(folder.name):
                self.assertTrue((folder / "teardown.txt").is_file(), "no teardown.txt")
                marks = self.marks(folder)
                logs = sorted(p.stem for p in folder.glob("bench-aged-*.jsonl"))
                self.assertEqual(sorted(marks), logs)
                # Only the last aged run is stopped by the bench; every earlier one ended.
                last = max(logs, key=lambda r: int(r.split("-")[2]))
                self.assertEqual(marks[last], STOPPED_BY_BENCH)
                self.assertTrue(all(marks[r] == ENDED for r in logs if r != last), marks)

    def test_committed_evidence_pairs_no_real_clock_with_the_virtual_one(self):
        # The live stream may carry real_ms and guest_date; nothing committed or
        # published may, and no count that grows with real time (heartbeats,
        # dates, breaths, total frames) is kept either.
        public = [p for root in (ROOT / "evidence", ROOT / "web" / "site" / "public")
                  for p in root.rglob("*") if p.is_file()]
        self.assertGreater(len(public), 0)
        for path in public:
            text = path.read_text(encoding="utf-8", errors="replace")
            for key in ('"guest_date"', '"real_ms"'):
                self.assertNotIn(key, text, path.relative_to(ROOT).as_posix())
        for folder in sorted(p for p in BENCH.iterdir() if p.is_dir()):
            with self.subTest(folder.name):
                kinds = {json.loads(line)["event"] for line in (folder / "frames.jsonl").read_text().splitlines()}
                self.assertLessEqual(kinds, {"hello", "twin", "fault", "watchdog"})
                self.assertFalse((folder / "frame-counts.json").exists())
                seen = json.loads((folder / "frame-kinds.json").read_text())
                self.assertTrue(seen and all(v is True for v in seen.values()), seen)
                self.assertNotIn("date", json.loads((folder / "snapshot.json").read_text()))
        for record in json.loads((BENCH / "runs.json").read_text())["runs"]:
            self.assertNotIn("frames", record)

    def test_the_panel_never_reads_the_real_time_clock(self):
        # The panel draws breaths from seq and value; real_ms is parsed, never shown.
        panel = (ROOT / "web" / "site" / "src" / "panel.ts").read_text()
        self.assertNotIn("real_ms", panel)

    def test_runs_json_agrees_with_the_marker_where_it_lists_aged_runs(self):
        manifest = json.loads((BENCH / "runs.json").read_text())
        listed = 0
        for record in manifest["runs"]:
            if "aged_runs" not in record:
                continue
            listed += 1
            marks = self.marks(BENCH / record["run_id"])
            self.assertEqual({r["run_id"]: r["status"] for r in record["aged_runs"]}, marks)
        self.assertGreater(listed, 0, "no bench record lists its aged runs")


class PanelFTest(unittest.TestCase):
    """--wait-for-f: the bench reads the bridge's own log for an F it did not send."""

    LOG = ("lnbridge: swap token loaded\n"
           "lnbridge: ready port=8080 prio=10 runmask=0x2 bench=/tmp/ln-bench\n"
           "lnbridge: swap-fixed: warpctl exit 0: warpctl: warpd recorded it at virtual day 6.300000: "
           "the aged copy's next start runs the fixed build\n")

    def test_the_bridge_log_names_each_warpctl_it_ran(self):
        self.assertEqual(bridge_swaps(self.LOG), [{"warpctl_exit": 0, "message": "warpctl: warpd recorded it at "
                                                  "virtual day 6.300000: the aged copy's next start runs the fixed build"}])
        self.assertEqual(bridge_swaps("lnbridge: swap token loaded\n"), [])
        self.assertEqual([s["warpctl_exit"] for s in bridge_swaps(
            "lnbridge: swap-fixed: warpctl exit 86: warpctl: no warpd\n"
            "lnbridge: swap-fixed: warpctl exit 1: warpctl: warpd refused\n")], [86, 1])

    def test_the_answer_rebuilt_from_the_log_follows_warpctls_exit(self):
        for code, status in ((0, 200), (1, 409), (86, 503), (2, 500)):
            answer = answer_from_log({"warpctl_exit": code, "message": "m"})
            self.assertEqual((answer["status"], answer["body"]["warpctl_exit"], answer["from"]),
                             (status, code, "lnbridge.err"))

    def test_a_rebuilt_answer_passes_the_before_the_fault_check(self):
        swap = answer_from_log(bridge_swaps(self.LOG)[0])
        slog = ("warpd.1 swap: the aged copy's next start runs the fixed build (requested at virtual day 6.3)\n"
                'warpd.1 logged fail {"reason":"table"}\n')
        self.assertTrue(swapped_before_fault(swap, slog))

    def test_the_wait_ends_only_between_frames(self):
        # Stream.until() calls done() after every line. If the F showed up in the bridge's log
        # between a frame's event: and data: lines and the wait ended there, that frame would be
        # lost (an aged STOPPED frame, say). A fake clock makes the log read land mid-frame.
        import bench

        frame = (b'event: twin\n', b'data: {"v":1,"twin":"aged","state":"ALIVE","pid":7,"restarts":0,'
                 b'"exe_sha256":"aaaaaaaaaaaa"}\n', b'\n')

        class Clock:
            now = 0.0

            def monotonic(self):
                return self.now

            def sleep(self, seconds):
                self.now += seconds

        clock = Clock()

        class Lines:
            lines = list(frame) * 4

            def readline(self):
                clock.now += 0.3  # each line arrives 0.3 s after the last
                return self.lines.pop(0) if self.lines else b""

        reads = []

        def bridge_log(command, timeout=120):
            reads.append(clock.now)
            return 0, self.LOG if len(reads) > 1 else ""  # no F at the first read, F after

        stream = Stream.__new__(Stream)
        stream.resp, stream.frames, stream.aborted, stream.broken, stream.silences = Lines(), [], False, False, 0
        saved = bench.sh, bench.time
        bench.sh, bench.time = bridge_log, clock
        try:
            bench.wait_for_f(stream, 60)
            stream.until(lambda frames: len(frames) >= 4, 60)
        finally:
            bench.sh, bench.time = saved
        self.assertGreaterEqual(len(reads), 2, "the bridge's log was read once only")
        self.assertEqual([(e, d["twin"]) for e, d, _ in stream.frames], [("twin", "aged")] * 4)

    def test_a_frame_cut_by_the_deadline_is_finished_by_the_next_wait(self):
        import bench

        class Clock:
            now = 0.0

            def monotonic(self):
                return self.now

        clock = Clock()

        class Lines:
            lines = [b'event: fault\n', b'data: {"v":1,"twin":"aged","defect":"table"}\n', b'\n',
                     b'event: twin\n', b'data: {"v":1,"twin":"aged"}\n', b'\n']

            def readline(self):
                clock.now += 0.3
                return self.lines.pop(0) if self.lines else b""

        stream = Stream.__new__(Stream)
        stream.resp, stream.frames, stream.aborted, stream.broken, stream.silences = Lines(), [], False, False, 0
        saved = bench.time
        bench.time = clock
        try:
            stream.until(lambda frames: False, 0.5)  # ends after the fault's data line, before its blank line
            self.assertEqual(stream.frames, [])
            stream.until(lambda frames: len(frames) >= 2, 5)
        finally:
            bench.time = saved
        self.assertEqual([e for e, _, _ in stream.frames], ["fault", "twin"])

    def test_wait_for_f_goes_with_neither_no_fkey_nor_fault(self):
        for argv in (["--wait-for-f", "60", "--no-fkey"], ["--wait-for-f", "60", "--fault", "rt"],
                     ["--wait-for-f", "0"], ["--wait-for-f", "-5"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    bench_main(argv)
                self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
