#!/usr/bin/env python3
"""Every product binary's dynamic imports, checked against the guest's own libraries.

    python3 -I tests/guest/symbols_final.py --evidence-dir DIR [--drop-library NAME]

For each binary built by engine/build.py at this commit (the engine, libwarp,
both ventd builds, and the two coreMQTT programs under test), read its
DT_NEEDED list and its undefined dynamic symbols. Find each needed library on
the running guest where the dynamic linker looks (/proc/boot, /lib, /usr/lib,
/lib/dll), pull every copy back, and follow their own DT_NEEDED lists, so the
whole load set is checked. A library's exports are read through its dynamic
segment (PT_DYNAMIC), so the image's copies in /proc/boot, which carry no
section headers, are read as they are.

An undefined symbol with GLOBAL binding that no library in the load set
exports is MISSING: the binary would fail to load or bind. A WEAK one is
listed apart (it binds to zero when absent, by design). Each binary is checked
against the copy the guest's search order finds first, and against every other
copy of the same library name found, so a difference between copies shows.

--drop-library NAME is the red control: the check runs as if no copy of NAME
were on the guest, so every binary that needs it must fail (the library NOT
FOUND, and its imports MISSING).

Guest libraries are copied to .private/symbols/ only (QNX files, never
committed). DIR/report.txt and DIR/result.json carry counts, the files'
SHA-256, and the names of any missing GLOBAL symbols (ours to fix).

Exit status: 0 when no binary has a missing GLOBAL symbol, 1 otherwise, 2 when
the binaries are not this commit's or a library could not be read.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from engine.run_counted import build_record_problem, git, guest  # noqa: E402

BINARIES = {
    "warpd": "build-qnx/engine/warpd",
    "warp-run": "build-qnx/engine/warp-run",
    "warpctl": "build-qnx/engine/warpctl",
    "lnwatch": "build-qnx/engine/lnwatch",
    "lnbridge": "build-qnx/engine/lnbridge",
    "longnight": "build-qnx/engine/longnight",
    "libwarp.so": "build-qnx/libwarp/libwarp.so",
    "ventd": "build-qnx/ventd/ventd",
    "ventd-fixed": "build-qnx/ventd/ventd-fixed",
    "mqtt-uptime-v2.2.0": "build-qnx/realprog/mqtt-uptime-v2.2.0",
    "mqtt-uptime-v2.3.0": "build-qnx/realprog/mqtt-uptime-v2.3.0",
}
SEARCH = ["/proc/boot", "/lib", "/usr/lib", "/lib/dll"]
PRIVATE = ROOT / ".private" / "symbols"

EHDR = struct.Struct("<16sHHIQQQIHHHHHH")
PHDR = struct.Struct("<IIQQQQQQ")
DYN = struct.Struct("<qQ")
SYM = struct.Struct("<IBBHQQ")
PT_LOAD, PT_DYNAMIC = 1, 2
DT_NULL, DT_NEEDED, DT_HASH, DT_STRTAB, DT_SYMTAB, DT_STRSZ, DT_SYMENT = 0, 1, 4, 5, 6, 10, 11
DT_GNU_HASH = 0x6FFFFEF5
GLOBAL, WEAK, UNIQUE = 1, 2, 10


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Dynamic:
    """DT_NEEDED and the dynamic symbol table, read through the program headers only."""

    def __init__(self, path: Path):
        data = path.read_bytes()
        ident, _, _, version, _, phoff, _, _, _, phentsize, phnum, _, _, _ = EHDR.unpack_from(data)
        if ident[:7] != b"\x7fELF\x02\x01\x01" or version != 1 or phentsize < PHDR.size:
            raise ValueError(f"{path.name}: not an ELF64 little-endian file with program headers")
        phdrs = [PHDR.unpack_from(data, phoff + i * phentsize) for i in range(phnum)]
        self.loads = [(p[3], p[5], p[2]) for p in phdrs if p[0] == PT_LOAD]  # vaddr, filesz, offset
        dyn = [p for p in phdrs if p[0] == PT_DYNAMIC]
        if len(dyn) != 1:
            raise ValueError(f"{path.name}: expected one PT_DYNAMIC")
        tags: dict[int, list[int]] = {}
        off, end = dyn[0][2], dyn[0][2] + dyn[0][5]
        while off + DYN.size <= end:
            tag, val = DYN.unpack_from(data, off)
            off += DYN.size
            if tag == DT_NULL:
                break
            tags.setdefault(tag, []).append(val)
        self.data = data
        strtab = self.at(tags[DT_STRTAB][0])
        self.strings = data[strtab:strtab + tags[DT_STRSZ][0]]
        self.needed = [self.name(v) for v in tags.get(DT_NEEDED, [])]
        symtab, syment = self.at(tags[DT_SYMTAB][0]), tags.get(DT_SYMENT, [SYM.size])[0]
        count = self.count(tags)
        self.symbols = []
        for i in range(1, count):
            name_off, info, other, shndx, _, _ = SYM.unpack_from(data, symtab + i * syment)
            name = self.name(name_off)
            if name:
                self.symbols.append((name, shndx != 0, info >> 4, other & 3))

    def at(self, vaddr: int) -> int:
        for start, size, offset in self.loads:
            if start <= vaddr < start + size:
                return vaddr - start + offset
        raise ValueError("an address in the dynamic section is outside every PT_LOAD")

    def name(self, offset: int) -> str:
        end = self.strings.index(b"\0", offset)
        return self.strings[offset:end].decode("utf-8", "surrogateescape")

    def count(self, tags: dict[int, list[int]]) -> int:
        if DT_HASH in tags:
            return struct.unpack_from("<II", self.data, self.at(tags[DT_HASH][0]))[1]
        if DT_GNU_HASH not in tags:
            raise ValueError("no DT_HASH or DT_GNU_HASH: cannot count the dynamic symbols")
        base = self.at(tags[DT_GNU_HASH][0])
        nbuckets, symoffset, bloom_size, _ = struct.unpack_from("<IIII", self.data, base)
        buckets = base + 16 + 8 * bloom_size
        last = max(struct.unpack_from(f"<{nbuckets}I", self.data, buckets) or (0,))
        if last < symoffset:
            return symoffset
        chain = buckets + 4 * nbuckets
        while not struct.unpack_from("<I", self.data, chain + 4 * (last - symoffset))[0] & 1:
            last += 1
        return last + 1

    def imports(self) -> list[tuple[str, int]]:
        return [(n, b) for n, d, b, _ in self.symbols if not d]

    def exports(self) -> set[str]:
        return {n for n, d, b, v in self.symbols if d and b in (GLOBAL, WEAK, UNIQUE) and v in (0, 3)}


def find_on_guest(name: str) -> list[str]:
    paths = " ".join(f"{d}/{name}" for d in SEARCH)
    res = guest("run", "--timeout", "30", "--", f"for f in {paths}; do [ -f $f ] && echo found $f; done; true")
    return [ln.split(" ", 1)[1].strip() for ln in res.stdout.splitlines() if ln.startswith("found ")]


def pull(remote: str) -> Path:
    local = PRIVATE / remote.strip("/").replace("/", "_")
    if guest("pull", remote, str(local)).returncode != 0:
        raise SystemExit(f"symbols_final: could not pull {remote}")
    return local


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--evidence-dir", type=Path, required=True, metavar="DIR")
    ap.add_argument("--drop-library", metavar="NAME", help="red control: treat NAME as absent from the guest")
    args = ap.parse_args(argv)
    out = args.evidence_dir.resolve()
    if out.parent != (ROOT / "evidence").resolve() or out.exists():
        ap.error("--evidence-dir must be a new folder directly under evidence/")
    code_sha = git("rev-parse", "HEAD")
    record_path = ROOT / "build-qnx" / "build-record.json"
    record = json.loads(record_path.read_text()) if record_path.exists() else None
    hashes = {n: sha(ROOT / rel) for n, rel in BINARIES.items() if (ROOT / rel).is_file()}
    problem = build_record_problem(record, code_sha, hashes, expected=BINARIES)
    if problem:
        print(f"symbols_final: {problem}")
        return 2
    PRIVATE.mkdir(parents=True, exist_ok=True)
    uname = guest("run", "--timeout", "30", "--", "uname -a").stdout.strip().splitlines()[-1]
    copies: dict[str, list[tuple[str, Dynamic, str]]] = {}  # name -> [(guest path, parsed, sha)] in search order

    def load_name(name: str) -> None:
        if name in copies:
            return
        found = [] if name == args.drop_library else find_on_guest(name)
        if not found:
            copies[name] = []
            return
        copies[name] = []
        for remote in found:
            local = pull(remote)
            copies[name].append((remote, Dynamic(local), sha(local)))
        for needed in copies[name][0][1].needed:
            load_name(needed)

    rows, lines, bad = [], [f"code_sha {code_sha}", f"guest {uname}", f"search order {' '.join(SEARCH)}"], 0
    if args.drop_library:
        lines.append(f"red control: {args.drop_library} treated as absent from the guest")
    lines.append("")
    for bname, rel in BINARIES.items():
        binary = Dynamic(ROOT / rel)
        for needed in binary.needed:
            load_name(needed)
        # The load set: every library reachable from the binary's DT_NEEDED, first copy in search order.
        seen, queue = [], list(binary.needed)
        while queue:
            n = queue.pop(0)
            if n in seen:
                continue
            seen.append(n)
            if copies.get(n):
                queue += copies[n][0][1].needed
        unresolved_libs = [n for n in seen if not copies.get(n)]
        per_copy = []
        # Check against the first copies, then once per alternative copy of any library.
        variants = [{n: 0 for n in seen if copies.get(n)}]
        for n in seen:
            for i in range(1, len(copies.get(n, []))):
                variants.append(dict(variants[0], **{n: i}))
        for v in variants:
            have = set().union(*(copies[n][i][1].exports() for n, i in v.items())) if v else set()
            imports = binary.imports()
            missing = sorted(n for n, b in imports if b != WEAK and n not in have)
            weak = sorted(n for n, b in imports if b == WEAK and n not in have)
            per_copy.append({"libraries": {copies[n][i][0]: copies[n][i][2] for n, i in v.items()},
                             "imports": len(imports), "missing_global": missing, "missing_weak_count": len(weak)})
        worst = max(len(c["missing_global"]) for c in per_copy)
        bad += worst + len(unresolved_libs)
        rows.append({"binary": bname, "file": rel, "sha256": hashes[bname], "needed": binary.needed,
                     "load_set": seen, "libraries_not_found": unresolved_libs, "checks": per_copy})
        first = per_copy[0]
        lines.append(f"{bname} ({rel}, sha256 {hashes[bname]})")
        lines.append(f"  needs {' '.join(binary.needed) or '(nothing)'}; load set {len(seen)} libraries"
                     + (f"; NOT FOUND on the guest: {' '.join(unresolved_libs)}" if unresolved_libs else ""))
        for c in per_copy:
            lines.append(f"  against {' '.join(sorted(c['libraries']))}: {c['imports']} imports, "
                         f"{len(c['missing_global'])} missing GLOBAL"
                         + (f" ({' '.join(c['missing_global'])})" if c["missing_global"] else "")
                         + f", {c['missing_weak_count']} unresolved WEAK")
        lines.append(f"  verdict: {'PASS' if not first['missing_global'] and worst == 0 and not unresolved_libs else 'FAIL'}")
    libs = {copy[0]: copy[2] for name in sorted(copies) for copy in copies[name]}
    lines += ["", "guest libraries read (path sha256):", *[f"  {p} {s}" for p, s in sorted(libs.items())]]
    rc = 0 if bad == 0 else 1
    lines.append(f"\nsymbols_final: {len(rows)} binaries, {bad} missing GLOBAL symbol(s) or library(ies): "
                 f"{'PASS' if rc == 0 else 'FAIL'}")
    out.mkdir()
    (out / "report.txt").write_text("\n".join(lines) + "\n")
    (out / "result.json").write_text(json.dumps({"code_sha": code_sha, "guest_uname": uname, "search": SEARCH,
                                                 "dropped_library": args.drop_library,
                                                 "binaries": rows, "guest_libraries_sha256": libs, "rc": rc},
                                                indent=1, sort_keys=True) + "\n")
    print("\n".join(lines))
    print(f"evidence: {out.relative_to(ROOT).as_posix()} rc={rc}")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
