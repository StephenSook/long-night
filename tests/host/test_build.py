"""engine/build.py builds the pinned commit's tree, whatever happens to HEAD meanwhile."""
import fcntl
import hashlib
import importlib.util
import io
import json
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
REAL_RUN = subprocess.run


def load_build():
    spec = importlib.util.spec_from_file_location("build_under_test", ROOT / "engine/build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BuildSourceTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.git("init", "-q")
        (self.root / "engine").mkdir()
        (self.root / "engine/Makefile").write_text("all:\n")
        self.git("add", "engine/Makefile")
        self.commit("A")
        self.sha_a = self.git("rev-parse", "HEAD").strip()
        self.build = load_build()
        self.build.ROOT = self.root

    def git(self, *args):
        return REAL_RUN(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=self.root,
                        capture_output=True, text=True, check=True).stdout

    def commit(self, text):
        (self.root / "engine/src.c").write_text(text)
        self.git("add", "engine/src.c")
        self.git("commit", "-qm", text)

    def fake_docker(self, during_build):
        """docker exec stand-in: 'make' copies the sources it was given into build-qnx/."""
        state = {}

        def run(cmd, *args, **kwargs):
            if cmd[0] != "docker":
                return REAL_RUN(cmd, *args, **kwargs)
            script = cmd[-1]
            if "make -C" in script:
                with tarfile.open(fileobj=io.BytesIO(kwargs["input"])) as tar:
                    state["built"] = tar.extractfile("engine/src.c").read()
                during_build()
                return subprocess.CompletedProcess(cmd, 0)
            if "-cf - build-qnx" in script:
                buf = io.BytesIO()
                with tarfile.open(fileobj=buf, mode="w") as tar:
                    info = tarfile.TarInfo("build-qnx/engine/warpd")
                    info.size = len(state["built"])
                    tar.addfile(info, io.BytesIO(state["built"]))
                return subprocess.CompletedProcess(cmd, 0, stdout=buf.getvalue())
            return subprocess.CompletedProcess(cmd, 0, stdout=b"")
        return run

    def run_build(self, argv, during_build=lambda: None):
        with mock.patch.object(self.build.subprocess, "run", self.fake_docker(during_build)), \
                mock.patch("sys.stdout", new_callable=io.StringIO):
            return self.build.main(argv)

    def record(self):
        path = self.root / "build-qnx/build-record.json"
        return json.loads(path.read_text()) if path.exists() else None

    def test_head_moving_mid_build_does_not_relabel_the_binaries(self):
        self.assertEqual(self.run_build([], during_build=lambda: self.commit("B")), 0)
        built = (self.root / "build-qnx/engine/warpd").read_bytes()
        self.assertEqual(built, b"A")
        self.assertEqual(self.record()["source_sha"], self.sha_a)

    def test_uncommitted_changes_never_reach_a_recorded_build(self):
        (self.root / "engine/src.c").write_text("dirty")
        self.assertEqual(self.run_build([]), 0)
        self.assertEqual((self.root / "build-qnx/engine/warpd").read_bytes(), b"A")
        self.assertEqual(self.record()["source_sha"], self.sha_a)

    def test_a_worktree_build_writes_no_record_and_removes_an_old_one(self):
        self.assertEqual(self.run_build([]), 0)
        self.assertIsNotNone(self.record())
        (self.root / "engine/src.c").write_text("dirty")
        self.assertEqual(self.run_build(["--worktree"]), 0)
        self.assertEqual((self.root / "build-qnx/engine/warpd").read_bytes(), b"dirty")
        self.assertIsNone(self.record())

    def test_record_hashes_the_archive_even_if_the_published_file_changes(self):
        extract = tarfile.TarFile.extractall

        def replace_warpd(tar, *args, **kwargs):
            extract(tar, *args, **kwargs)
            (self.root / "build-qnx/engine/warpd").write_bytes(b"dirty")

        with mock.patch.object(tarfile.TarFile, "extractall", replace_warpd):
            self.assertEqual(self.run_build([]), 0)
        self.assertEqual(self.record()["artifacts"]["build-qnx/engine/warpd"], hashlib.sha256(b"A").hexdigest())

    def test_all_build_modes_lock_publication(self):
        extract = tarfile.TarFile.extractall

        def check_lock(tar, *args, **kwargs):
            extract(tar, *args, **kwargs)
            with (self.root / "build-qnx/.build.lock").open("a") as other:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)

        with mock.patch.object(tarfile.TarFile, "extractall", check_lock):
            for args in ([], ["engine"], ["--worktree"]):
                with self.subTest(args=args):
                    self.assertEqual(self.run_build(args), 0)

    def test_a_failed_make_leaves_no_record(self):
        self.assertEqual(self.run_build([]), 0)
        with mock.patch.object(self.build.subprocess, "run",
                               lambda cmd, *a, **k: subprocess.CompletedProcess(cmd, 2)
                               if cmd[0] == "docker" else REAL_RUN(cmd, *a, **k)), \
                mock.patch("sys.stderr", new_callable=io.StringIO):
            self.assertEqual(self.build.main([]), 2)
        self.assertIsNone(self.record())


if __name__ == "__main__":
    unittest.main()
