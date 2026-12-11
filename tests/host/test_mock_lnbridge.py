import errno
import io
import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from urllib.request import urlopen

from host.mock_lnbridge import (
    DEFAULT_LOG, GARBAGE, Replay, ReplayServer, connection_injection, frame,
)


def unpack(chunk):
    event, data = chunk.decode().strip().splitlines()
    return event.removeprefix("event: "), json.loads(data.removeprefix("data: "))


class MockReplayTest(unittest.TestCase):
    def setUp(self):
        self.replay = Replay.load(DEFAULT_LOG, fault_at=1)

    def test_verified_log_and_frame_labels(self):
        with DEFAULT_LOG.open() as stream:
            rows = list(map(json.loads, stream))
        frames = list(map(unpack, self.replay.frames(10, None)))
        self.assertEqual(frames[0][0], "hello")
        self.assertTrue(all(data["v"] == 1 and data["mode"] == "REPLAY" for _, data in frames))
        self.assertEqual(frames[0][1]["source_file"], DEFAULT_LOG.name)
        self.assertEqual(frames[0][1]["source_kind"], "reference-model")
        self.assertEqual(frames[0][1]["guest_uname"], rows[0]["guest_uname"])
        self.assertEqual(dict(frames)["fault"]["receipt_sha256"], rows[-1]["normalized_sha256"])
        self.assertEqual(dict(frames)["fault"]["virtual_day"], 248.551348)

    def test_table_and_speed_select_the_recorded_failure(self):
        replay = Replay.load(DEFAULT_LOG.with_name("model-ward-quiet.jsonl"), speed=2)
        self.assertIsNone(replay.snapshot(49)["fault"])
        self.assertEqual(replay.snapshot(50)["fault"]["defect"], "table")
        self.assertEqual(replay.snapshot(50)["fault"]["virtual_day"], 170.666667)

    def test_stopped_and_restarting_aged_twin_sends_no_breaths(self):
        for step, state in [(10, "STOPPED"), (20, "RESTARTING")]:
            with self.subTest(step=step):
                rows = list(map(unpack, self.replay.frames(step, self.replay.snapshot(step - 1))))
                self.assertEqual(dict(rows)["twin"]["state"], state)
                self.assertEqual([row["twin"] for kind, row in rows if kind == "breath"], ["rt"])
                self.assertEqual("heartbeat" in dict(rows), step % 4 == 0)
        self.assertIn("heartbeat", dict(map(unpack, self.replay.frames(12, self.replay.snapshot(11)))))

        rows = list(map(unpack, self.replay.frames(30, self.replay.snapshot(29))))
        self.assertEqual(dict(rows)["twin"]["restarts"], 1)
        self.assertEqual(dict(rows)["twin"]["pid"], 203)
        self.assertIsNotNone(self.replay.snapshot(30)["fault"])
        self.assertNotIn("fault", dict(rows))
        breaths = {data["twin"]: data for kind, data in rows if kind == "breath"}
        self.assertEqual(breaths["rt"]["seq"], 30)
        self.assertEqual(breaths["aged"]["seq"], 0)

    def test_corrupt_log_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / DEFAULT_LOG.name
            path.write_bytes(DEFAULT_LOG.read_bytes().replace(b'"tick":0', b'"tick":1'))
            with self.assertRaisesRegex(ValueError, "normalized_sha256 mismatch"):
                Replay.load(path)

    def test_injection_boundaries_and_bad_bytes(self):
        self.assertIsNone(connection_injection(0.9, 2, 1))
        self.assertEqual(connection_injection(1, 2, 1), "garbage")
        self.assertEqual(connection_injection(2, 2, 1), "close")
        with self.assertRaises(json.JSONDecodeError):
            unpack(GARBAGE)
        self.assertEqual(frame("date", {"guest_date": "line\n"}), b'event: date\ndata: {"guest_date":"line\\n"}\n\n')

    def test_http_snapshot_and_stream(self):
        try:
            server = ReplayServer(0, self.replay, kill_at=0.2, garbage_at=0.1)
        except PermissionError as error:
            if error.errno not in (errno.EPERM, errno.EACCES):
                raise
            self.skipTest(f"loopback bind denied: {error}")
        with server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                with urlopen(base + "/snapshot.json", timeout=2) as response:
                    self.assertEqual(response.headers["Access-Control-Allow-Origin"], "*")
                    self.assertEqual(json.load(response)["hello"], self.replay.hello)
                with urlopen(base + "/events", timeout=2) as response:
                    self.assertEqual(response.headers.get_content_type(), "text/event-stream")
                    chunks = io.BytesIO(response.read())
                    self.assertEqual(unpack(chunks.readline() + chunks.readline())[0], "hello")
                    self.assertIn(GARBAGE, chunks.read())
            finally:
                server.shutdown()
                thread.join(timeout=2)
