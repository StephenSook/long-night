#!/bin/sh
# One multi-process run on the QNX guest: two processes (or one process with
# two threads) of tests/guest/mp_group under one warpd --hold. Used by
# engine/run_mp_counted.py for the counted runs of the 2026-12-11 PREREG
# amendment, and by tests/guest/planted_mp.py for planted runs.
#
# usage: run_mp.sh <dir> <log> <header> <case> <rounds> [extra warpd args...]
#   case: ties | threads | refuse | stall | msg
# Right before the launch it re-hashes every binary against <dir>/SUMS and
# prints "runmp-hashes <dir> ok"; on any difference it stops with exit 3.
# Each member starts from a launcher subshell that waits for /dev/warp and
# then execs warp-run and mp_group, so the member keeps the subshell's pid;
# warpd admits exactly those pids (--admit-only, once each) and moves virtual
# time only once all have joined. The exact warpd and warp-run arguments are
# printed as runmp-launch lines from the same variables used to launch. Extra
# warpd arguments (planted tests only) are printed on the warpd line too.
# Then one line "runmp-status <log> m0=N m1=N warpd=N" (m1=- with one process).
B=$1; L=$2; H=$3; CASE=$4; ROUNDS=$5
if [ $# -lt 5 ]; then echo "runmp: usage: run_mp.sh <dir> <log> <header> <case> <rounds> [warpd args...]"; exit 2; fi
shift 5
if [ -e /dev/warp ]; then echo "runmp: /dev/warp already exists; another warpd is running"; exit 90; fi
n=0
names=
while read -r want name; do
  got=$(openssl dgst -sha256 -r "$B/$name")
  got=${got%% *}
  if [ "$got" != "$want" ]; then echo "runmp: $name hash $got differs from the batch's $want"; exit 3; fi
  n=$((n+1))
  names="$names $name"
done < "$B/SUMS"
if [ "$names" != " warpd warp-run libwarp.so mp_group" ]; then
  echo "runmp: $B/SUMS lists$names, want warpd warp-run libwarp.so mp_group, in that order"; exit 3
fi
echo "runmp-hashes $B ok"
case $CASE in
  ties|refuse) R0=lead; R1=follow; N=2 ;;
  stall) R0=a; R1=b; N=2 ;;
  msg) R0=server; R1=client; N=2 ;;
  threads) R0=both; R1=; N=1 ;;
  *) echo "runmp: unknown case $CASE"; exit 2 ;;
esac
TAG=$(basename "$L" .jsonl)
WR0="--lib $B/libwarp.so --member 0 --events"
WR1="--lib $B/libwarp.so --member 1 --events"
( i=0; while [ ! -e /dev/warp ] && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done
  if [ ! -e /dev/warp ]; then echo "runmp: warpd did not attach /dev/warp"; exit 91; fi
  exec $B/warp-run $WR0 -- $B/mp_group $CASE $R0 $TAG $ROUNDS ) &
P0=$!
WD_ARGS="--runmask 8 --hold --closed-group --admit-only $P0"
if [ $N -eq 2 ]; then
  ( i=0; while [ ! -e /dev/warp ] && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done
    if [ ! -e /dev/warp ]; then echo "runmp: warpd did not attach /dev/warp"; exit 91; fi
    exec $B/warp-run $WR1 -- $B/mp_group $CASE $R1 $TAG $ROUNDS ) &
  P1=$!
  WD_ARGS="$WD_ARGS --admit-only $P1"
fi
WD_ARGS="$WD_ARGS --exit-when-empty"
sudo -n $B/warpd $WD_ARGS "$@" --log "$L" --header "$H" 2>"$L.warpd.err" &
WP=$!
echo "runmp-launch warpd $WD_ARGS $*"
echo "runmp-launch warp-run0 $WR0 -- mp_group $CASE $R0 $TAG $ROUNDS"
if [ $N -eq 2 ]; then echo "runmp-launch warp-run1 $WR1 -- mp_group $CASE $R1 $TAG $ROUNDS"; fi
wait $P0
S0=$?
S1=-
if [ $N -eq 2 ]; then wait $P1; S1=$?; fi
wait $WP
WS=$?
cat "$L.warpd.err"
echo "runmp-status $L m0=$S0 m1=$S1 warpd=$WS"
[ "$WS" -eq 0 ]
