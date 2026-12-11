#!/bin/sh
# One counted or smoke run on the QNX guest. Pushed to /tmp/ln/ by
# engine/run_counted.py together with warpd, warp-run, libwarp.so and ventd.
#
# usage: run1.sh <log> <header> -- <ventd args...>
# The host runner builds the whole ventd command line (engine/run_counted.py).
# Prints one line "run1-status <log> ventd=N warpd=N", which the runner reads.
# The event log is written by warpd.
# ventd starts from a launcher subshell that execs warp-run and then ventd,
# so ventd keeps the subshell's pid; warpd admits only that one process
# (--admit-only), so no other guest process, not even a child of ventd, can
# join the run or log.
L=$1; H=$2
if [ "$3" != "--" ]; then echo "run1: usage: run1.sh <log> <header> -- <ventd args...>"; exit 2; fi
shift 3
B=/tmp/ln
if [ -e /dev/warp ]; then echo "run1: /dev/warp already exists; another warpd is running"; exit 90; fi
( i=0; while [ ! -e /dev/warp ] && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done
  if [ ! -e /dev/warp ]; then echo "run1: warpd did not attach /dev/warp"; exit 91; fi
  exec $B/warp-run --lib $B/libwarp.so --member 0 --events -- $B/ventd "$@" ) &
VP=$!
sudo -n $B/warpd --runmask 8 --admit-only $VP --log "$L" --header "$H" --exit-when-empty 2>"$L.warpd.err" &
WP=$!
wait $VP
VS=$?
wait $WP
WS=$?
cat "$L.warpd.err"
echo "run1-status $L ventd=$VS warpd=$WS"
# The host runner reads both statuses and decides whether the run counts; this
# script's own status only says whether warpd finished normally.
[ "$WS" -eq 0 ]
