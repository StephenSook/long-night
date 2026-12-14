#!/usr/bin/env python3
"""Build Long Night's boot image (ifs-ln.bin) from the QEMU quickstart image, plus our files.

    python3 -I tools/build_ifs_ln.py --out <guest dir>/ifs-ln.bin [--trial]

The recipe follows Pull Over's (tools/build_ifs_po.py in that repo). Nothing
from QNX is in this repository (licence 4.6(g)); the image is built in the
qnx-dev container from the installed SDP and never committed.

 1. In the container, extract every file of the quickstart IFS
    ($HOME/qnx800/images/qemu/qemu/output/ifs.bin) with dumpifs.
 2. Rewrite the quickstart's own buildfile (output/build/ifs.build) so every
    file comes from that extraction. The startup and kernel lines keep their
    place, but both binaries come from the installed SDP, because mkifs links
    them for the image. "+optional" is dropped, so a missing file stops the
    build instead of going missing.
 3. Add config/ifs/slm-ln.xml to the system SLM config: once the root file
    system and the network are up it runs /proc/boot/ln-boot.sh, which starts
    our own SLM instance (/dev/slm_lnboot) on /proc/boot/longnight-boot.xml.
 4. Add our files (config/ifs/ln-files.txt) to /proc/boot, plus two generated
    ones: longnight-boot.xml (config/slm/longnight.xml with /proc/boot paths
    and the bench folder /tmp/ln-boot) and ln-image.txt, the manifest that
    `longnight check` verifies: the commit, and the SHA-256 of every file we
    added as it sits in the image. mkifs strips our ELF files and writes each
    file's place in the image into its program headers (p_paddr), so the image
    is built twice: the first build gives the stripped files' hashes (p_paddr
    zeroed) for the manifest, the second carries that manifest.
 5. Extract the second image and compare it with the quickstart's, entry by
    entry: every quickstart file and link must still be there with the same
    content (p_paddr zeroed). Only slm.cfg and the kernel may differ, the
    added entries must be exactly ours, and every one of them must match the
    manifest.

The binaries must come from engine/build.py at the commit checked out now
(build-qnx/build-record.json), and the scripts and configs are taken from that
commit (git show), so the manifest's code_sha names exactly what is in the
image. --trial uses build-qnx/ and the working tree as they are and writes
"build trial" into the manifest.

The manifest is also written beside the image (<out>.manifest).

The output must not be the shared stock image (qnx-env/qemu-run/ifs.bin):
another guest boots from it. Exit 0 when the image was built and every
comparison passed.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import io
import json
import secrets
import re
import subprocess
import sys
import tarfile
import xml.parsers.expat
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.run_counted import build_record_problem  # noqa: E402

CONTAINER = "qnx-dev"
# A private folder in the container for each build, so two builds can never
# mix their files or publish each other's image.
WORK = f"/tmp/ln-ifs-{secrets.token_hex(6)}"
QUICKSTART = "$HOME/qnx800/images/qemu/qemu/output"
FILES = ROOT / "config" / "ifs" / "ln-files.txt"
MAY_DIFFER = {"proc/boot/slm.cfg", "proc/boot/procnto-smp-instr"}
GENERATED = ("longnight-boot.xml", "ln-image.txt")

# Runs inside the container (python3 there). argv: work dir, quickstart output dir.
INNER = r'''
import os, re, sys
work, qs = sys.argv[1], sys.argv[2]
x = f"{work}/x"
src = open(f"{qs}/build/ifs.build").read().splitlines()
target = os.environ["QNX_TARGET"]

def extracted(name):
    p = f"{x}/proc/boot/{name}"
    if not os.path.isfile(p):
        sys.exit(f"build_ifs_ln: {name} is not in the quickstart image")
    return p

out, depth, files = [], 0, 0
attr = re.compile(r"^((?:\[[^\]]*\]\s*)*)(.*)$")
for line in src:
    s = line.strip()
    if depth:
        out.append(line)
        if s == "}":
            depth -= 1
        continue
    if s.startswith("[search="):
        out.append(f"[search={target}/x86_64/boot/sys:{target}/x86_64]")
        continue
    if s == "[+optional]" or not s or s.startswith("#"):
        if s != "[+optional]":
            out.append(line)
        continue
    attrs, rest = attr.match(s).groups()
    if rest.endswith("{"):
        out.append(line)
        depth += 1
        continue
    if "type=link" in attrs or not rest:
        out.append(line)
        continue
    name, _, host = rest.partition("=")
    name, host = name.strip(), host.strip()
    if not host:
        name, host = os.path.basename(name), name
    if name == "slm.cfg":
        out.append(f"{attrs}slm.cfg={work}/slm.cfg")
    else:
        out.append(f"{attrs}{name}={extracted(name)}")
    files += 1

slm = open(f"{x}/proc/boot/slm.cfg").read()
snippet = open(f"{work}/ln/slm-ln.xml").read()
if slm.count("</SLM:system>") != 1:
    sys.exit("build_ifs_ln: the quickstart slm.cfg does not end its system once")
open(f"{work}/slm.cfg", "w").write(slm.replace("</SLM:system>", snippet + "</SLM:system>"))

out += ["", "#############################################", "### Long Night (tools/build_ifs_ln.py)",
        "#############################################"]
for row in open(f"{work}/ln/rows.txt"):
    name, perms = row.split()
    if os.path.exists(f"{x}/proc/boot/{name}"):
        sys.exit(f"build_ifs_ln: {name} is already in the quickstart image")
    out.append(f"[uid=0 gid=0 perms={perms}] {name}={work}/ln/{name}")
    files += 1
open(f"{work}/ifs-ln.build", "w").write("\n".join(out) + "\n")
print(f"buildfile lines={len(out)} files={files}")
'''

# Runs inside the container. argv: old extraction, new extraction. Prints one JSON object.
COMPARE = r'''
import hashlib, json, os, struct, sys
old, new = sys.argv[1], sys.argv[2]

def entries(root):
    out = {}
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, root)
            if os.path.islink(p):
                out[rel] = "link:" + os.readlink(p)
            elif os.path.isfile(p):
                out[rel] = p
    return out

def body(path):
    b = bytearray(open(path, "rb").read())
    if b[:4] == b"\x7fELF" and b[4] == 2:
        phoff, = struct.unpack_from("<Q", b, 32)
        phentsize, phnum = struct.unpack_from("<HH", b, 54)
        for k in range(phnum):
            struct.pack_into("<Q", b, phoff + k * phentsize + 24, 0)
    return bytes(b)

a, b = entries(old), entries(new)
same = lambda n: (a[n] == b[n]) if a[n].startswith("link:") or b[n].startswith("link:") else body(a[n]) == body(b[n])
added = sorted(set(b) - set(a))
print(json.dumps({
    "old": len(a), "old_files": sum(not v.startswith("link:") for v in a.values()),
    "missing": sorted(set(a) - set(b)), "added": added,
    "changed": sorted(n for n in set(a) & set(b) if not same(n)),
    "added_sha256": {n: hashlib.sha256(body(b[n])).hexdigest() for n in added if not b[n].startswith("link:")},
}))
'''


def boot_config(text: str) -> str:
    """config/slm/longnight.xml for the boot image: /proc/boot paths, bench folder /tmp/ln-boot."""
    components = text.count("<SLM:component ")
    commands = re.findall(r"<SLM:command>/tmp/ln-bench/bin/([A-Za-z0-9_.-]+)</SLM:command>", text)
    if components == 0 or len(commands) != components:
        raise SystemExit("build_ifs_ln: every bench component must run a script from /tmp/ln-bench/bin")
    out = re.sub(r"<SLM:command>/tmp/ln-bench/bin/([A-Za-z0-9_.-]+)</SLM:command>",
                 r"<SLM:command>/proc/boot/\1</SLM:command>\n        <SLM:args>/tmp/ln-boot</SLM:args>", text)
    out = ("<!-- Generated by tools/build_ifs_ln.py from config/slm/longnight.xml: the same bench, run from\n"
           "     /proc/boot with its state in /tmp/ln-boot, under /dev/slm_lnboot. -->\n" + out)
    xml.parsers.expat.ParserCreate().Parse(out, True)
    return out


def git(*args: str, text: bool = True):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=text, check=True).stdout


def sh(cmd: str, stdin: bytes | None = None, check: bool = True) -> subprocess.CompletedProcess:
    full = f"source ~/qnx800/qnxsdp-env.sh >/dev/null && {cmd}"
    r = subprocess.run(["docker", "exec", "-i", CONTAINER, "bash", "-c", full], input=stdin, capture_output=True)
    if check and r.returncode != 0:
        sys.stderr.write(r.stdout.decode(errors="replace") + r.stderr.decode(errors="replace"))
        raise SystemExit(f"build_ifs_ln: failed: {cmd}")
    return r


def rows(commit: str | None = None) -> list[tuple[str, str, str]]:
    text = FILES.read_text() if commit is None else git("show", f"{commit}:{FILES.relative_to(ROOT).as_posix()}")
    return [tuple(r.split()) for r in text.splitlines() if r.strip() and not r.startswith("#")]


def our_files(trial: bool, commit: str, mapping: list[tuple[str, str, str]] | None = None) -> dict[str, tuple[bytes, str]]:
    """Every file we add, name -> (bytes, perms): binaries from build-qnx/, the rest from the commit."""
    files = {}
    if mapping is None:
        mapping = rows(None if trial else commit)
    for name, host, perms in mapping:
        if host.startswith("build-qnx/") or trial:
            data = (ROOT / host).read_bytes()
        else:
            data = git("show", f"{commit}:{host}", text=False)
        files[name] = (data, perms)
    config = (ROOT / "config/slm/longnight.xml").read_text() if trial else git("show", f"{commit}:config/slm/longnight.xml")
    files["longnight-boot.xml"] = (boot_config(config).encode(), "0444")
    return files


def manifest(files: dict[str, tuple[bytes, str]], commit: str, trial: bool, in_image: dict[str, str]) -> bytes:
    """The manifest: every added file but the manifest itself, hashed as it sits in the first image."""
    prereg = git("log", "-1", "--format=%H", commit, "--", "docs/PREREG.md").strip()
    lines = ["longnight-image/1", f"code_sha {commit}", f"prereg_sha {prereg}"]
    if trial:
        lines.append("build trial")
    for name in sorted(n for n in files if n != "ln-image.txt"):
        digest = in_image.get(f"proc/boot/{name}")
        if digest is None:
            raise SystemExit(f"build_ifs_ln: {name} is not in the first image")
        lines.append(f"file {name} {digest}")
    return ("\n".join(lines) + "\n").encode()


def build_image(files: dict[str, tuple[bytes, str]], trial: bool, commit: str) -> dict:
    """Builds ifs-ln.bin in the container from the quickstart and our files; returns the comparison."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        def add(name: str, data: bytes) -> None:
            info = tarfile.TarInfo(f"ln/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        for name, (data, _) in files.items():
            add(name, data)
        add("rows.txt", "".join(f"{n} {perms}\n" for n, (_, perms) in files.items()).encode())
        add("slm-ln.xml", (ROOT / "config" / "ifs" / "slm-ln.xml").read_bytes() if trial
            else git("show", f"{commit}:config/ifs/slm-ln.xml", text=False))
    sh(f"rm -rf {WORK} && mkdir -p {WORK}/x && tar -xf - -C {WORK}", stdin=buf.getvalue())
    sh(f"dumpifs -x -d {WORK}/x {QUICKSTART}/ifs.bin >/dev/null 2>&1; test -f {WORK}/x/proc/boot/slm.cfg")
    r = sh(f"python3 -I - {WORK} {QUICKSTART}", stdin=INNER.encode())
    print(r.stdout.decode().strip())
    r = sh(f"cd {WORK} && mkifs ifs-ln.build ifs-ln.bin > mkifs.log 2>&1", check=False)
    if r.returncode != 0:
        print(sh(f"tail -5 {WORK}/mkifs.log", check=False).stdout.decode().strip())
        raise SystemExit(f"build_ifs_ln: mkifs failed rc={r.returncode}")
    sh(f"rm -rf {WORK}/y && mkdir {WORK}/y && (dumpifs -x -d {WORK}/y {WORK}/ifs-ln.bin >/dev/null 2>&1; true)")
    return json.loads(sh(f"python3 -I - {WORK}/x {WORK}/y", stdin=COMPARE.encode()).stdout)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, type=Path, help="where to write ifs-ln.bin")
    ap.add_argument("--trial", action="store_true", help="use build-qnx/ and the working tree as they are")
    args = ap.parse_args()
    out = args.out.resolve()
    if out.name == "ifs.bin" or out.parent.name == "qemu-run":
        raise SystemExit("build_ifs_ln: refusing to write the shared stock image or its folder")
    commit = git("rev-parse", "HEAD").strip()
    mapping = rows(None if args.trial else commit)
    files = our_files(args.trial, commit, mapping)
    if not args.trial:
        record_path = ROOT / "build-qnx" / "build-record.json"
        record = json.loads(record_path.read_text()) if record_path.exists() else None
        binaries = {n: h for n, h, _ in mapping if h.startswith("build-qnx/")}
        hashes = {n: hashlib.sha256(files[n][0]).hexdigest() for n in binaries}
        problem = build_record_problem(record, commit, hashes, binaries)
        if problem:
            raise SystemExit(f"build_ifs_ln: {problem}")
    files["ln-image.txt"] = (b"longnight-image/1\n", "0444")  # first build: a placeholder manifest
    cmp = build_image(files, args.trial, commit)
    files["ln-image.txt"] = (manifest(files, commit, args.trial, cmp["added_sha256"]), "0444")
    cmp = build_image(files, args.trial, commit)
    ours = {f"proc/boot/{n}" for n in files}
    changed = [n for n in cmp["changed"] if n not in MAY_DIFFER]
    print(f"compare: quickstart entries={cmp['old']} files={cmp['old_files']} added={len(cmp['added'])}")
    print(f"compare: changed (allowed)={[n for n in cmp['changed'] if n in MAY_DIFFER]}")
    listed = {f"proc/boot/{line.split()[1]}": line.split()[2]
              for line in files["ln-image.txt"][0].decode().splitlines() if line.startswith("file ")}
    wrong = sorted(n for n, want in listed.items() if cmp["added_sha256"].get(n) != want)
    bad = False
    for what, items in (("missing from our image", cmp["missing"]), ("content changed", changed),
                        ("added but not ours", sorted(set(cmp["added"]) - ours)),
                        ("ours but not added", sorted(ours - set(cmp["added"]))),
                        ("added file differs from the manifest", wrong)):
        if items:
            print(f"FAIL {what}: {items}")
            bad = True
    if cmp["old_files"] < 60 or len(listed) < len(mapping):
        print(f"FAIL read only {cmp['old_files']} quickstart files or {len(listed)} manifest rows")
        bad = True
    if bad:
        return 1
    data = sh(f"cat {WORK}/ifs-ln.bin && rm -rf {WORK}").stdout
    out.parent.mkdir(parents=True, exist_ok=True)
    # The image and, beside it, its manifest (tests/guest/boot_check.py compares
    # it with the booted guest's /proc/boot/ln-image.txt) are published as a
    # pair: under a lock, each written to a temporary name and renamed.
    with (out.parent / (out.name + ".lock")).open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for path, body in ((out, data), (out.with_name(out.name + ".manifest"), files["ln-image.txt"][0])):
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_bytes(body)
            tmp.replace(path)
    print(f"manifest: code_sha {commit} files {len(listed)}{' (trial)' if args.trial else ''}")
    print(f"wrote {out} bytes={len(data)} sha256={hashlib.sha256(data).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
