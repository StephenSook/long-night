"""The real-program check: upstream coreMQTT files are byte-identical to the pinned commits, and only the glue is ours."""
import hashlib
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "realprog" / "coremqtt"


def git_blob(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


class UpstreamPinsTest(unittest.TestCase):
    def setUp(self):
        self.pins = json.loads((BASE / "pins.json").read_text())

    def test_every_vendored_file_matches_its_pin(self):
        for tag, release in self.pins["releases"].items():
            folder = ROOT / release["folder"]
            on_disk = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
            self.assertEqual(on_disk, sorted(release["files"]), f"{tag}: files differ from the pins")
            for rel, pin in release["files"].items():
                data = (folder / rel).read_bytes()
                with self.subTest(tag=tag, file=rel):
                    self.assertEqual(git_blob(data), pin["git_blob"])
                    self.assertEqual(hashlib.sha256(data).hexdigest(), pin["sha256"])

    def test_the_pins_name_the_two_releases_and_the_fix(self):
        self.assertEqual(sorted(self.pins["releases"]), ["v2.2.0", "v2.3.0"])
        self.assertEqual(self.pins["releases"]["v2.2.0"]["commit"], "59c8c4c32e1b1d2c5c3155e67171c53d34c93a87")
        self.assertEqual(self.pins["releases"]["v2.3.0"]["commit"], "3f4cedc1ad027d76b2f00c2f83481b212b7a8632")
        self.assertEqual(self.pins["bug"]["fix_commit"], "e40e9a32d6a24401f4f46fc32da62409a948c5ab")

    def test_the_bug_and_its_fix_are_in_the_vendored_sendBuffer(self):
        old = (BASE / "upstream-v2.2.0/source/core_mqtt.c").read_text()
        new = (BASE / "upstream-v2.3.0/source/core_mqtt.c").read_text()
        self.assertIn("timeoutMs = pContext->getTime() + MQTT_SEND_TIMEOUT_MS;", old)
        self.assertIn("if( pContext->getTime() >= timeoutMs )", old)
        self.assertNotIn("if( pContext->getTime() >= timeoutMs )", new)
        self.assertIn("calculateElapsedTime( pContext->getTime(), startTime ) >= ( MQTT_SEND_TIMEOUT_MS )", new)

    def test_only_the_glue_and_the_build_file_are_ours(self):
        ours = sorted(p.relative_to(BASE).as_posix() for p in BASE.rglob("*")
                      if p.is_file() and not p.relative_to(BASE).as_posix().startswith("upstream-"))
        self.assertEqual(ours, ["Makefile", "glue/mqtt_uptime.c", "pins.json"])
        glue = (BASE / "glue/mqtt_uptime.c").read_text()
        self.assertIn("OUR GLUE", glue.splitlines()[0])


if __name__ == "__main__":
    unittest.main()
