#!/usr/bin/env python3
"""Read a macOS `script -r` recording, and render it as terminal frames for a film take.

`script -r <file> <command...>` runs the command in a pseudo-terminal and stores
the session as records. Each record is a little-endian header (length u64,
seconds u64, microseconds u32, direction u32: 's' start, 'i' input, 'o'
output, 'e' end) followed by that many bytes. The seconds are a wall clock, so
the raw file stays with the private captures; the repo keeps its SHA-256 and
the decoded output.

The render draws a label, the command that was run (given by the caller, as a
shell line equivalent to the recorded argv), and the output as it arrived, each
state shown for exactly as long as it lasted in the recording, then a hold.

Usage:
  python3 -I tools/script_rec.py text <rec>
  <python with Pillow> tools/script_rec.py render <rec> <out-dir> --command LINE --label TEXT [--hold S]

render writes <out-dir>/frames/*.png (2560 x 1440), concat.txt and take.mkv
(lossless FFV1, variable frame rate); it needs Pillow, ffmpeg and the macOS
Menlo and SF fonts.
"""
from __future__ import annotations

import argparse
import codecs
import re
import struct
import subprocess
import sys
from pathlib import Path

HDR = struct.Struct("<QQII")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][A-Za-z0-9]")
PARTIAL_ANSI = re.compile(r"\x1b(?:\[[0-9;?]*|[()])?\Z")

WIDTH, HEIGHT = 2560, 1440
MARGIN, PAD = 96, 56
BG, BOX, LABEL_INK, CMD_INK, OUT_INK = "#0b0d17", "#05060c", "#f3ead2", "#3cc8a4", "#e6e6e6"
MONO = "/System/Library/Fonts/Menlo.ttc"
SANS = "/System/Library/Fonts/SFNS.ttf"


def parse(data: bytes) -> list[tuple[float, str, bytes]]:
    """Records as (seconds since the start record, direction, bytes)."""
    recs, i = [], 0
    while i < len(data):
        if len(data) - i < HDR.size:
            raise ValueError("truncated record header")
        n, sec, usec, d = HDR.unpack_from(data, i)
        i += HDR.size
        if len(data) - i < n:
            raise ValueError("truncated record body")
        recs.append((sec + usec / 1e6, chr(d), data[i:i + n]))
        i += n
    if not recs or recs[0][1] != "s" or recs[-1][1] != "e":
        raise ValueError("recording has no start or no end record")
    t0, prev = recs[0][0], recs[0][0]
    for t, _, _ in recs:
        if t < prev:
            raise ValueError("record times go backwards")
        prev = t
    return [(round(t - t0, 6), d, b) for t, d, b in recs]


class Screen:
    """Just enough of a terminal: carriage return, newline, backspace, overwrite."""

    def __init__(self) -> None:
        self.lines, self.col = [""], 0
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.pending = ""

    def feed(self, raw: bytes) -> None:
        text = self.pending + self.decoder.decode(raw)
        partial = PARTIAL_ANSI.search(text)
        self.pending = partial.group() if partial else ""
        self.write(ANSI.sub("", text.removesuffix(self.pending)))

    def write(self, text: str) -> None:
        for ch in text:
            if ch == "\n":
                self.lines.append("")
                self.col = 0
            elif ch == "\r":
                self.col = 0
            elif ch == "\b":
                self.col = max(0, self.col - 1)
            elif ch == "\t":
                self.write(" " * (8 - self.col % 8))
            elif ch >= " ":
                line = self.lines[-1].ljust(self.col)
                self.lines[-1] = line[:self.col] + ch + line[self.col + 1:]
                self.col += 1


def states(recs: list[tuple[float, str, bytes]]) -> list[tuple[float, list[str]]]:
    """The screen at the start and after each output record."""
    scr = Screen()
    out = [(0.0, list(scr.lines))]
    for t, d, b in recs:
        if d == "o" and b:
            scr.feed(b)
            out.append((t, list(scr.lines)))
    return out


def text(recs: list[tuple[float, str, bytes]]) -> str:
    return "\n".join(states(recs)[-1][1])


def plan(recs: list[tuple[float, str, bytes]], hold: float) -> list[tuple[list[str], float]]:
    """Each state with how long it stays on screen; the last one also gets the hold."""
    st, end = states(recs), recs[-1][0]
    return [(lines, (st[i + 1][0] if i + 1 < len(st) else end + hold) - t) for i, (t, lines) in enumerate(st)]


def wrap(line: str, cols: int) -> list[str]:
    return [line[i:i + cols] for i in range(0, len(line), cols)] or [""]


def render(rec: Path, out: Path, command: str, label: str, hold: float) -> int:
    from PIL import Image, ImageDraw, ImageFont

    recs = parse(rec.read_bytes())
    mono, sans = ImageFont.truetype(MONO, 40), ImageFont.truetype(SANS, 46)
    adv, line_h = mono.getlength("M"), 58
    box = (MARGIN, 210, WIDTH - MARGIN, HEIGHT - MARGIN)
    cols = int((box[2] - box[0] - 2 * PAD) // adv)
    rows = int((box[3] - box[1] - 2 * PAD) // line_h)
    (out / "frames").mkdir(parents=True, exist_ok=True)
    cmd_lines = wrap("$ " + command, cols)
    concat = []
    for n, (lines, dur) in enumerate(plan(recs, hold)):
        body = [(ln, CMD_INK) for ln in cmd_lines]
        for ln in lines:
            body += [(w, OUT_INK) for w in wrap(ln, cols)]
        body = body[-rows:]
        img = Image.new("RGB", (WIDTH, HEIGHT), BG)
        draw = ImageDraw.Draw(img)
        draw.text((MARGIN, 96), label, font=sans, fill=LABEL_INK)
        draw.rounded_rectangle(box, radius=28, fill=BOX)
        for i, (ln, ink) in enumerate(body):
            draw.text((box[0] + PAD, box[1] + PAD + i * line_h), ln, font=mono, fill=ink)
        name = f"frames/{n:05d}.png"
        img.save(out / name)
        concat += [f"file '{name}'", f"duration {dur:.3f}"]
    concat.append(concat[-2])
    (out / "concat.txt").write_text("\n".join(concat) + "\n")
    enc = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
                          "-i", "concat.txt", "-c:v", "ffv1", "-level", "3", "-pix_fmt", "bgr0",
                          "-fps_mode", "vfr", "take.mkv"], cwd=out)
    return enc.returncode


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("text")
    p.add_argument("rec", type=Path)
    p = sub.add_parser("render")
    p.add_argument("rec", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--command", required=True)
    p.add_argument("--label", required=True)
    p.add_argument("--hold", type=float, default=4.0)
    a = ap.parse_args(argv)
    if a.cmd == "text":
        print(text(parse(a.rec.read_bytes())), end="")
        return 0
    return render(a.rec, a.out, a.command, a.label, a.hold)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
