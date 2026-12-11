#!/bin/sh
# One counted or smoke run on the QNX guest. Pushed to /tmp/ln/ by
# engine/run_counted.py together with warpd, warp-run, libwarp.so and ventd.
#
# usage: run1.sh <log> <header> <defect> <period_ms> [ventd args...]
# Prints "ventd exit N" and "warpd exit N". The event log is written by warpd.
# ventd starts from a launcher subshell, and warpd admits only that process
# tree (--admit-from), so no other guest process can join the run or log.
L=$1; H=$2; D=$3; P=$4
shift 4
B=/tmp/ln
if [ -e /dev/warp ]; then echo "run1: /dev/warp already exists; another warpd is running"; exit 90; fi
( i=0; while [ ! -e /dev/warp ] && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done
  exec $B/warp-run --lib $B/libwarp.so --member 0 --events -- $B/ventd --defect "$D" --period-ms "$P" "$@" ) &
VP=$!
sudo -n $B/warpd --runmask 8 --admit-from $VP --log "$L" --header "$H" --exit-when-empty 2>"$L.warpd.err" &
WP=$!
wait $VP
echo "ventd exit $?"
wait $WP
echo "warpd exit $?"
cat "$L.warpd.err"
