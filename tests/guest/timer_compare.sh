#!/bin/sh
# The same timer calls on the kernel's own timers and under libwarp, on the QNX
# guest (tests/guest/timer_compare.c). Both programs must exit 0 and print all
# their lines, and the two outputs, which hold counts only, must be the same.
# Then one case libwarp cannot give the kernel's answer for: its run must be
# VOID. Exit 0 when all of that holds, 1 when it does not, 2 when a program or
# warpd did not run as it should.
# usage: timer_compare.sh [unit_ms]   (the real-time run's unit, default 200)
# Push warpd, warp-run, libwarp.so and timer_compare to /tmp/ln first. A host
# test sets LN_DIR and LN_WARP.
B=${LN_DIR:-/tmp/ln}
W=${LN_WARP:-/dev/warp}
if [ -e "$W" ]; then echo "timer_compare: $W already exists; another warpd is running"; exit 2; fi

# as_member OUTPUT ARGUMENT [warpd option ...]: one run of timer_compare under a
# fresh warpd. Sets MS and WS to the two exit statuses. warpd ends when its
# member has left. One that never joined would leave it waiting, so it gets 10 s.
as_member() {
  out=$1; arg=$2; shift 2
  sudo -n "$B/warpd" --runmask 8 --exit-when-empty "$@" 2>"$B/tc-warpd.err" &
  wp=$!
  i=0
  while [ ! -e "$W" ] && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done
  if [ ! -e "$W" ]; then echo "timer_compare: warpd did not attach $W"; kill_warpd; exit 2; fi
  "$B/warp-run" --lib "$B/libwarp.so" --member 0 -- "$B/timer_compare" "$arg" > "$out" 2>&1
  MS=$?
  i=0
  while kill -0 $wp 2>/dev/null && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done
  if kill -0 $wp 2>/dev/null; then echo "timer_compare: warpd did not end after its member"; kill_warpd; exit 2; fi
  wait $wp
  WS=$?
}
# sudo passes the signal on to warpd.
kill_warpd() { sudo -n kill $wp 2>/dev/null; wait $wp 2>/dev/null; }

"$B/timer_compare" "${1:-200}" > "$B/tc-kernel.txt" 2>&1
KS=$?
as_member "$B/tc-libwarp.txt" 1000
echo "kernel exit $KS, libwarp exit $MS, warpd exit $WS"
echo "--- kernel timers ---"; cat "$B/tc-kernel.txt"
echo "--- libwarp timers ---"; cat "$B/tc-libwarp.txt"
for f in tc-kernel.txt tc-libwarp.txt; do
  if [ "$(tail -n 1 "$B/$f")" != "complete" ]; then echo "--- NOT COMPLETE: $f ---"; exit 2; fi
done
if [ $KS -ne 0 ] || [ $MS -ne 0 ] || [ $WS -ne 0 ]; then echo "--- A PROGRAM FAILED ---"; exit 2; fi
if cmp -s "$B/tc-kernel.txt" "$B/tc-libwarp.txt"; then echo "--- same ---"; else echo "--- DIFFERENT ---"; exit 1; fi

rm -f "$B/tc-shared.jsonl"
echo '{"type":"header"}' > "$B/tc-shared.hdr"
as_member "$B/tc-shared.txt" shared --log "$B/tc-shared.jsonl" --header "$B/tc-shared.hdr"
echo "--- a timer and kill() raise one blocked signal: member exit $MS, warpd exit $WS ---"
grep -o '"reason":"[^"]*"' "$B/tc-shared.jsonl"
if [ $MS -ne 0 ] || [ $WS -ne 0 ]; then echo "--- A PROGRAM FAILED ---"; exit 2; fi
if tail -n 1 "$B/tc-shared.jsonl" | grep -q '"outcome":"VOID"'; then echo "--- VOID, as it must be ---"; exit 0; fi
echo "--- NOT VOID ---"
exit 1
