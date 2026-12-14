#!/bin/sh
# The same timer calls on the kernel's own timers and under libwarp, on the QNX
# guest (tests/guest/timer_compare.c). The two outputs hold counts only and must
# be the same. Exit 0 when they are, 1 when they differ.
# usage: timer_compare.sh [unit_ms]   (the real-time run's unit, default 200)
# Push warpd, warp-run, libwarp.so and timer_compare to /tmp/ln first.
B=/tmp/ln
if [ -e /dev/warp ]; then echo "timer_compare: /dev/warp already exists; another warpd is running"; exit 90; fi
$B/timer_compare "${1:-200}" > $B/tc-kernel.txt 2>&1
echo "kernel exit $?"
sudo -n $B/warpd --runmask 8 --exit-when-empty 2>$B/tc-warpd.err &
WP=$!
i=0
while [ ! -e /dev/warp ] && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done
if [ ! -e /dev/warp ]; then echo "timer_compare: warpd did not attach /dev/warp"; exit 91; fi
$B/warp-run --lib $B/libwarp.so --member 0 -- $B/timer_compare 1000 > $B/tc-libwarp.txt 2>&1
echo "libwarp exit $?"
wait $WP
echo "--- kernel timers ---"; cat $B/tc-kernel.txt
echo "--- libwarp timers ---"; cat $B/tc-libwarp.txt
if cmp -s $B/tc-kernel.txt $B/tc-libwarp.txt; then echo "--- same ---"; exit 0; fi
echo "--- DIFFERENT ---"
exit 1
