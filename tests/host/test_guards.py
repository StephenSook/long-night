import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.check_banned_api import scan
from tools.numbers import published_values

ROOT = Path(__file__).resolve().parents[2]


class GuardsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def write(self, relative, content):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def copy_tool(self, name):
        target = self.root / "tools" / name
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / "tools" / name, target)

    def cli(self, name, *args):
        return subprocess.run([sys.executable, str(self.root / "tools" / name), *args],
                              capture_output=True, text=True)

    def test_numbers_detect_edited_readme_marker_and_unknown_key(self):
        self.copy_tool("numbers.py")
        (self.root / "host").mkdir()
        shutil.copyfile(ROOT / "host/refmodel.py", self.root / "host/refmodel.py")
        shutil.copytree(ROOT / "scenarios", self.root / "scenarios")
        evidence = ROOT / "evidence/forecast/calibration.json"
        self.write("evidence/forecast/calibration.json", evidence.read_text(encoding="utf-8"))
        self.write("README.md", "No markers here.")
        with self.subTest("empty"):
            self.assertEqual(self.cli("numbers.py", "--check").returncode, 1)
        self.write("README.md", "Day <!-- n:table_day -->170.67<!-- /n -->.\n")
        self.write("docs/example.md", "<!-- n:table_capacity -->4,096<!-- /n -->")
        self.write("web/page.html", "<!-- n:wrap_day_6 -->248.551348<!-- /n -->")
        forecast = "<!-- n:forecast_final_block_hits -->"
        hits = published_values()["forecast_final_block_hits"]
        self.write("docs/FORECAST.md", f"{forecast}{hits}<!-- /n -->")
        with self.subTest("incomplete"):
            self.assertEqual(self.cli("numbers.py", "--check").returncode, 1)
        for name in ("FORECAST.md", "SCENARIOS.md"):
            self.write(f"docs/copy-{name}", (ROOT / "docs" / name).read_text())
        control = self.cli("numbers.py", "--check")
        self.assertEqual(control.returncode, 0, control.stdout + control.stderr)
        self.assertIn("checked 32 marker", control.stdout)
        self.write("docs/FORECAST.md", f"{forecast}{int(hits) + 1}<!-- /n -->")
        red = self.cli("numbers.py", "--check")
        self.assertEqual(red.returncode, 1, red.stdout + red.stderr)
        self.assertIn(f"docs/FORECAST.md:1: forecast_final_block_hits expected {hits!r}", red.stdout)
        self.write("docs/FORECAST.md", f"{forecast}{hits}<!-- /n -->")
        self.write("README.md", "Day <!-- n:table_day -->170.68<!-- /n -->.\n")
        red = self.cli("numbers.py", "--check")
        self.assertEqual(red.returncode, 1, red.stdout + red.stderr)
        self.assertIn("README.md:1: table_day expected '170.67', got '170.68'", red.stdout)
        self.write("README.md", "<!-- n:unknown -->170.67<!-- /n -->")
        red = self.cli("numbers.py", "--check")
        self.assertEqual(red.returncode, 1, red.stdout + red.stderr)
        self.assertIn("unknown number key", red.stdout)
        listed = self.cli("numbers.py", "--list")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertEqual(dict(line.split("=", 1) for line in listed.stdout.splitlines()),
                         published_values())

    def test_log_with_private_timing_field_fails_licence_guard(self):
        self.copy_tool("check_banned_api.py")
        field = "per_" + "wake"
        path = "evidence/fixture.jsonl"
        self.write(path, json.dumps({"detail": {"used": 4, "note": f"label {field}"}}))
        control = self.cli("check_banned_api.py", "--min-sources", "0")
        self.assertEqual(control.returncode, 0, control.stdout + control.stderr)
        self.write(path, json.dumps({"detail": {field: 42}}))
        red = self.cli("check_banned_api.py", "--min-sources", "0")
        self.assertEqual(red.returncode, 1, red.stdout + red.stderr)
        self.assertIn(f"{path}:1: private timing field {field}", red.stdout)

    def test_private_fields_in_nested_docs_and_escaped_json(self):
        self.write("docs/.examples/example.md", "wake_" + "cost: 4")
        self.write("evidence/fixture.jsonl", r'{"\u006es_per_' + 'wake":1}')
        results = scan(self.root)
        self.assertEqual(len(results), 2)
        self.assertIn("docs/.examples/example.md:1", results[0])
        self.assertIn("evidence/fixture.jsonl:1", results[1])

    def test_banned_source_tokens_and_build_flag(self):
        examples = [
            "Sched" + "Ctl(\n SCHED_" + "APS_CREATE_PARTITION, arg, size);",
            'open("/pp' + 's/example");',
            "ha" + "m_attach();",
            "io-" + "pkt",
            "Q" + "net",
            "sys" + "logd",
            "Interrupt" + "Attach(1);",
            'std :: ' + 'format("fixture");',
            "std ::" + " jthread worker;",
            "#include <" + "expected>",
            "std :: " + "print();",
        ]
        self.write("src/fixture.cpp", "\n".join(examples))
        self.write("Makefile", "CXXFLAGS += -std=gnu" + "++20\n")
        self.assertEqual(len(scan(self.root)), 12)

    def test_guest_source_folders_are_scanned(self):
        folders = ("engine/warpd", "ventd", "probes", "libwarp", "tests/guest",
                   "realprog/coremqtt/glue", "docs/codelab/src")
        for folder in folders:
            self.write(f"{folder}/fixture.c", "Interrupt" + "Attach(1);")
        self.write("tools/fixture.py", "Interrupt" + "Attach(1)")
        found = scan(self.root)
        self.assertCountEqual([f.split(":")[0] for f in found], [f"{d}/fixture.c" for d in folders])
        self.assertFalse(any(f.startswith("tools/") for f in found))

    def test_missing_tracked_files_do_not_count_toward_scan_floor(self):
        self.copy_tool("check_repo.py")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        files = [f"sample{i}" for i in range(5)]
        for name in files:
            self.write(name, "sample")
        subprocess.run(["git", "add", "--", *files], cwd=self.root, check=True)
        self.assertEqual(self.cli("check_repo.py").returncode, 0)
        for name in files:
            (self.root / name).unlink()
        result = self.cli("check_repo.py")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("walked only 0 files", result.stderr)

    def test_interrupt_attach_thread_and_event_are_allowed(self):
        self.write("engine/fixture.c", "Interrupt" + "AttachThread(1, 0);\nInterrupt" + "AttachEvent(1, &ev, 0);\n")
        self.assertEqual(scan(self.root), [])
        self.write("engine/fixture.c", "Interrupt" + "Attach (1, h, 0, 0, 0);\n")
        self.assertEqual(len(scan(self.root)), 1)

    def test_a_scan_below_the_source_floor_fails(self):
        self.copy_tool("check_banned_api.py")
        self.write("engine/one.c", "int x;\n")
        self.write("ventd/two.c", "int y;\n")
        empty = self.cli("check_banned_api.py")
        self.assertEqual(empty.returncode, 1, empty.stdout)
        self.assertIn("FAIL scanned 2 C/C++ file(s)", empty.stdout)
        self.assertEqual(self.cli("check_banned_api.py", "--min-sources", "2").returncode, 0)

    def test_the_repo_meets_the_source_floor(self):
        result = subprocess.run([sys.executable, str(ROOT / "tools/check_banned_api.py")],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout)
        scanned = int(re.search(r"(\d+) C/C\+\+ file\(s\) scanned", result.stdout).group(1))
        self.assertGreaterEqual(scanned, 30)

    def test_clock_comparison_fields_are_refused_on_the_wire(self):
        speed = "speed" + "up"
        self.write("engine/lnbridge/fixture.cpp", 'std::string s = "{\\"v\\":1,\\"' + speed + '\\":2}";\n')
        self.write("web/panel/fixture.js", "const frame = {" + "rat" + "io: 3};\n")
        self.write("config/fixture.json", '{"virtual_days_per_real_' + 'minute": 4}\n')
        self.write("docs/prose.md", "The panel shows both clocks; it states no " + "rat" + "io.\n")
        self.write("web/site/README.md", "- Text and ground pairs, contrast " + "rat" + "io: 13.38\n")
        self.write("web/site/base.css", ".card { aspect-" + "rat" + "io: 16 / 9; }\n")
        self.write("docs/timing.md", "per_" + "wake: 12\n")
        found = scan(self.root)
        self.assertEqual(len(found), 4, found)
        self.assertTrue(any(f.startswith("docs/timing.md:1: private timing field per_wake") for f in found))
        self.assertTrue(any(f.startswith("engine/lnbridge/fixture.cpp:1: private timing field " + speed) for f in found))
        self.assertTrue(any(f.startswith("web/panel/fixture.js:1") for f in found))
        self.assertTrue(any(f.startswith("config/fixture.json:1") for f in found))

    def test_clock_comparison_keys_in_subscripts_and_setters_are_refused(self):
        sp = "speed" + "up"
        forms = {
            "tests/guest/sub.py": f'payload["{sp}"] = 3\n',
            "web/panel/sub.js": "frame['rat" + "io'] = 1\n",
            "web/panel/computed.js": "const f = {[`x_fast" + "er`]: 2}\n",
            "web/panel/map.js": f'm.set("{sp}", 4)\n',
            "tests/guest/attr.py": f'setattr(o, "{sp}", 1)\n',
            "engine/lnbridge/sub.cpp": 'j["days_per_min' + 'ute"] = x;\n',
            "web/panel/read.ts": f'const v = frame["{sp}"]\n',
        }
        for path, text in forms.items():
            self.write(path, text)
        self.write("web/panel/fine.js", 'frame["value"] = 1; if (k == "ratio") {}\n')
        found = scan(self.root)
        self.assertEqual(sorted(f.split(":")[0] for f in found), sorted(forms), found)

    def test_a_trailer_after_a_control_byte_is_still_found(self):
        from tools.check_trailers import offending, parse_log
        co = "Co-" + "authored-by"
        log = f"aaa\nFix\x01 with a control byte\n\n{co}: Someone <x@y>\n\0bbb\nClean\n\0"
        self.assertEqual(offending(parse_log(log)), ["aaa"])

    def test_a_setter_whose_receiver_is_a_call_is_refused(self):
        self.write("web/panel/call.js", 'Reflect.set(getPayload(), "per_' + 'wake", 5)\n')
        self.write("tests/guest/call.py", 'setattr(make(a, b), "speed' + 'up", 1)\n')
        self.assertEqual(sorted(f.split(":")[0] for f in scan(self.root)), ["tests/guest/call.py", "web/panel/call.js"])

    def test_a_setter_with_a_space_before_its_parenthesis_is_refused(self):
        self.write("web/panel/space.js", 'm.set ("speed' + 'up", 1)\n')
        self.assertEqual([f.split(":")[0] for f in scan(self.root)], ["web/panel/space.js"])

    def test_attribution_lines_are_refused_and_sentences_pass(self):
        from tools.check_trailers import offending
        co, gen = "Co-" + "Authored-By", "Gene" + "rated with"
        bad = [("a", f"Fix\n\n{co}: Someone <x@y>"), ("b", f"Fix\n\n{co.lower()}: s"),
               ("c", f"PR\n\n\U0001F916 {gen} [Tool](https://example.com)"), ("d", f"Fix\n\n- {gen} a tool"),
               ("g", f"Body\n\n{gen} [Claude Code](https://claude.com/claude-code)")]
        good = [("e", "Merge\n\nweb/site/src/qnx-map.json is re" + gen.lower() + " the script"),
                ("f", "Explain how attribution is checked")]
        self.assertEqual(offending(bad + good), ["a", "b", "c", "d", "g"])

    def test_real_time_counts_are_refused_with_a_value_and_pass_once_removed(self):
        po, sc = "pol" + "ls", "sca" + "ns"
        self.write("evidence/planted/run.txt", f"warpd: done events=3 releases=1440 {sc}=1445 {po}=5\n")
        self.write("docs/note.md", f"{sc}: 12\n")
        self.write("evidence/serial/boot.log", f"warpd: done {sc}=[removed] {po}=[removed]\n")
        found = scan(self.root)
        self.assertEqual(sorted(f.split(":")[0] for f in found), ["docs/note.md", "evidence/planted/run.txt",
                                                                   "evidence/planted/run.txt"], found)

    def test_other_schedctl_requests_and_standard_cpp_are_allowed(self):
        self.write("libwarp/fixture.c", "SchedCtl(SCHED_GET, arg, size);")
        self.write("qnx/Makefile", "CXXFLAGS += -std=c++20\n")
        self.assertEqual(scan(self.root), [])
