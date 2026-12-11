#!/bin/sh
# One real-program run on the QNX guest, launched the way a counted run is
# (engine/guest/run1.sh): binaries re-hashed against the batch's SUMS right
# before the launch, warpd --admit-only for the launched process, warp-run
# --one-thread --events, warpd writing the event log.
#
# usage: run_real.sh <dir> <log> <header> <program> -- <program args...>
# <program> is a file name in <dir>; realprog/run_real.py pushes it there.
# Prints "real-hashes <dir> ok", two "real-launch" lines, warpd's stderr, and
# one line "real-status <log> prog=N warpd=N", which the runner reads.
B=$1; L=$2; H=$3; P=$4
if [ "$5" != "--" ]; then echo "run_real: usage: run_real.sh <dir> <log> <header> <program> -- <args...>"; exit 2; fi
shift 5
if [ -e /dev/warp ]; then echo "run_real: /dev/warp already exists; another warpd is running"; exit 90; fi
n=0
while read -r want name; do
  got=$(openssl dgst -sha256 -r "$B/$name")
  got=${got%% *}
  if [ "$got" != "$want" ]; then echo "run_real: $name hash $got differs from the batch's $want"; exit 3; fi
  n=$((n+1))
done < "$B/SUMS"
if [ "$n" -ne 5 ]; then echo "run_real: $B/SUMS lists $n binaries, want 5"; exit 3; fi
grep -q " $P\$" "$B/SUMS" || { echo "run_real: $P is not in the batch's SUMS"; exit 3; }
echo "real-hashes $B ok"
WR_ARGS="--lib $B/libwarp.so --member 0 --events --one-thread"
( i=0; while [ ! -e /dev/warp ] && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done
  if [ ! -e /dev/warp ]; then echo "run_real: warpd did not attach /dev/warp"; exit 91; fi
  exec $B/warp-run $WR_ARGS -- "$B/$P" "$@" ) &
VP=$!
WD_ARGS="--runmask 8 --admit-only $VP --exit-when-empty"
sudo -n $B/warpd $WD_ARGS --log "$L" --header "$H" 2>"$L.warpd.err" &
WP=$!
echo "real-launch warp-run $WR_ARGS"
echo "real-launch warpd $WD_ARGS"
wait $VP
VS=$?
wait $WP
WS=$?
cat "$L.warpd.err"
echo "real-status $L prog=$VS warpd=$WS"
[ "$WS" -eq 0 ]
