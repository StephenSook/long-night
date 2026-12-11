#!/usr/bin/env python3
"""Find which libwarp wrappers a libc call reaches through the dynamic symbol table.

A coverage row's red run must show the call on real time. QNX libc builds some
calls on others through its PLT (usleep calls nanosleep, nanosleep calls
timer_timeout, which calls TimerTimeout). With LD_PRELOAD those inner calls land
in libwarp, so a mutant that leaves out only the outer wrapper still runs on
virtual time. The chain of a wrapper is every libwarp wrapper that libc's own
version of the call can reach: through PLT calls to other wrapped names, and
through libc's local functions. The mutant for a row leaves out the whole chain
(docs/PREREG.md, 2026-12-11 amendment).

Input is the text of `objdump -d` of the guest's libc (the QNX binary itself
stays private and is never committed). Output is JSON: the libc's SHA-256 as
given, and for each wrapper its sorted chain, the wrapper itself first.

Usage: python3 -I tools/libc_chains.py <objdump.txt> <libc-sha256> <wrapper> [...]
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict

FUNC = re.compile(r"^[0-9a-f]+ <([^>]+)>:$")
CALL = re.compile(r"\s(?:call|jmp)\s+[0-9a-f]+ <([^>+]+)>\s*$")
# Paths that run only when the program is already failing (stack protector,
# fortify checks, abort and exit) are not followed: a timed call never returns
# through them.
FAILING = re.compile(r"^(?:__stack_chk_fail|__ssp_fail|__chk_fail|__longjmp_chk_fail|__fortify_fail\w*|abort|exit|_exit)$")


def call_graph(text: str) -> dict[str, set[str]]:
    """Each function's direct call and tail-jump targets (name, or name@plt)."""
    graph: dict[str, set[str]] = defaultdict(set)
    current = None
    for line in text.splitlines():
        m = FUNC.match(line)
        if m:
            current = m.group(1)
            graph[current]
            continue
        if current is None:
            continue
        m = CALL.search(line)
        if m and m.group(1) != current:
            graph[current].add(m.group(1))
    return dict(graph)


def chain(graph: dict[str, set[str]], wrapper: str, wrapped: set[str]) -> list[str]:
    """Wrappers reachable from libc's own `wrapper` when those wrappers are left out."""
    if wrapper not in graph:
        raise KeyError(f"libc has no function named {wrapper}")
    found = {wrapper}
    seen = {wrapper}
    todo = [wrapper]
    while todo:
        fn = todo.pop()
        for target in graph.get(fn, ()):
            name = target[:-4] if target.endswith("@plt") else target
            if FAILING.match(name):
                continue
            if target.endswith("@plt") and name in wrapped:
                found.add(name)
            # A PLT call to a name libwarp leaves out lands in libc's own copy,
            # and a local call stays in libc: follow both.
            if name not in seen and name in graph:
                seen.add(name)
                todo.append(name)
    return [wrapper] + sorted(found - {wrapper})


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    text = open(argv[0], encoding="utf-8", errors="replace").read()
    libc_sha, wrappers = argv[1], argv[2:]
    if not re.fullmatch(r"[0-9a-f]{64}", libc_sha):
        print("libc_chains: the second argument must be the libc SHA-256", file=sys.stderr)
        return 2
    graph = call_graph(text)
    wrapped = set(wrappers)
    try:
        chains = {w: chain(graph, w, wrapped) for w in wrappers}
    except KeyError as e:
        print(f"libc_chains: {e.args[0]}", file=sys.stderr)
        return 1
    print(json.dumps({"libc_sha256": libc_sha, "chains": chains}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
