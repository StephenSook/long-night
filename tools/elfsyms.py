#!/usr/bin/env python3
"""List named dynamic symbols in an ELF64 little-endian file."""

from __future__ import annotations

import argparse
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

ELF_HEADER = struct.Struct("<16sHHIQQQIHHHHHH")
SECTION_HEADER = struct.Struct("<IIQQQQIIQQ")
SYMBOL = struct.Struct("<IBBHQQ")
SHT_STRTAB = 3
SHT_DYNSYM = 11
SHN_UNDEF = 0
SHN_XINDEX = 0xFFFF
EXPORT_BINDINGS = {1, 2, 10}  # Global, weak, GNU unique.
EXPORT_VISIBILITIES = {0, 3}  # Default, protected.


@dataclass(frozen=True)
class Symbol:
    name: str
    section_index: int
    binding: int
    visibility: int

    @property
    def defined(self) -> bool:
        return self.section_index != SHN_UNDEF

    @property
    def exported(self) -> bool:
        return (self.defined and self.binding in EXPORT_BINDINGS
                and self.visibility in EXPORT_VISIBILITIES)


def _slice(data: bytes, offset: int, size: int, label: str) -> bytes:
    if offset + size > len(data):
        raise ValueError(f"{label} extends beyond end of file")
    return data[offset:offset + size]


def _name(data: bytes, offset: int, label: str) -> str:
    if offset >= len(data):
        raise ValueError(f"{label} string offset is out of bounds")
    end = data.find(b"\0", offset)
    if end < 0:
        raise ValueError(f"{label} string has no terminator")
    return data[offset:end].decode("utf-8", errors="surrogateescape")


def read_symbols(path: Path) -> list[Symbol]:
    data = path.read_bytes()
    if len(data) < ELF_HEADER.size:
        raise ValueError("truncated ELF header")
    (ident, _, _, version, _, _, shoff, _, ehsize, _, _, shentsize, shnum,
     shstrndx) = ELF_HEADER.unpack_from(data)
    if ident[:7] != b"\x7fELF\x02\x01\x01" or version != 1:
        raise ValueError("expected ELF64 little-endian version 1")
    if not ELF_HEADER.size <= ehsize <= len(data):
        raise ValueError("invalid ELF header size")
    if shoff < ehsize or shentsize < SECTION_HEADER.size or shoff + shentsize > len(data):
        raise ValueError("missing or invalid ELF section headers")
    section_zero = SECTION_HEADER.unpack_from(data, shoff)
    shnum = shnum or section_zero[5]
    shstrndx = section_zero[6] if shstrndx == SHN_XINDEX else shstrndx
    if not 0 < shstrndx < shnum or shoff + shnum * shentsize > len(data):
        raise ValueError("invalid section count or section name index")
    sections = [SECTION_HEADER.unpack_from(data, shoff + index * shentsize)
                for index in range(shnum)]

    def strings(index: int, label: str) -> bytes:
        if not 0 < index < shnum or sections[index][1] != SHT_STRTAB:
            raise ValueError(f"{label} must be a string table")
        table = _slice(data, sections[index][4], sections[index][5], label)
        if not table or table[0] != 0 or table[-1] != 0:
            raise ValueError(f"invalid {label} string table")
        return table

    names = strings(shstrndx, "section names")
    section_names = [_name(names, section[0], "section name") for section in sections]
    if section_names.count(".dynsym") != 1:
        raise ValueError("expected exactly one .dynsym section")
    symtab = sections[section_names.index(".dynsym")]
    _, section_type, _, _, offset, size, link, _, _, entry_size = symtab
    if (section_type != SHT_DYNSYM or entry_size < SYMBOL.size
            or size < entry_size or size % entry_size):
        raise ValueError("invalid .dynsym layout")
    dynstr = strings(link, ".dynstr")
    if section_names[link] != ".dynstr":
        raise ValueError(".dynsym does not link to .dynstr")
    if offset + size > len(data):
        raise ValueError(".dynsym extends beyond end of file")
    result = []
    for position in range(offset, offset + size, entry_size):
        name_offset, info, other, section, _, _ = SYMBOL.unpack_from(data, position)
        name = _name(dynstr, name_offset, "symbol name")
        if name:
            result.append(Symbol(name, section, info >> 4, other & 3))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    try:
        symbols = read_symbols(args.binary)
    except (OSError, ValueError) as error:
        print(f"{args.binary}: {error}", file=sys.stderr)
        return 2
    for symbol in sorted(symbols, key=lambda item: (not item.defined, item.name)):
        print(f"{'DEFINED' if symbol.defined else 'UNDEFINED'} {symbol.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
