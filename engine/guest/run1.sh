#!/bin/sh
# One counted or smoke run on the QNX guest. engine/run_counted.py makes a
# private folder for each batch of runs (mkdir -m 700), pushes warpd,
# warp-run, libwarp.so, ventd, this script and SUMS (the SHA-256 of each
# binary it checked) into it, and launches everything from that folder, so
# another tool writing /tmp/ln (coverage, a planted test) cannot swap a binary
# under the run.
#
# usage: run1.sh <dir> <log> <header> -- <ventd args...>
# The host runner builds the whole ventd command line (engine/run_counted.py).
# Right before the launch it re-hashes every binary against <dir>/SUMS and
# prints "run1-hashes <dir> ok"; on any difference it stops with exit 3 and
# no status line. Then it prints one line "run1-status <log> ventd=N warpd=N",
# which the runner reads. The event log is written by warpd.
# ventd starts from a launcher subshell that execs warp-run and then ventd,
# so ventd keeps the subshell's pid; warpd admits only that one process
# (--admit-only), so no other guest process, not even a child of ventd, can
# join the run or log. warp-run --one-thread sets ventd's thread limit to 1,
# so ventd cannot start a second thread that warpd's scan might miss.
# warpd's stderr (its reader self-test line and its done line) is printed
# after the run; the runner requires the self-test line for a counted run.
B=$1; L=$2; H=$3
if [ "$4" != "--" ]; then echo "run1: usage: run1.sh <dir> <log> <header> -- <ventd args...>"; exit 2; fi
shift 4
if [ -e /dev/warp ]; then echo "run1: /dev/warp already exists; another warpd is running"; exit 90; fi
n=0
while read -r want name; do
  got=$(openssl dgst -sha256 -r "$B/$name")
  got=${got%% *}
  if [ "$got" != "$want" ]; then echo "run1: $name hash $got differs from the batch's $want"; exit 3; fi
  n=$((n+1))
done < "$B/SUMS"
if [ "$n" -ne 4 ]; then echo "run1: $B/SUMS lists $n binaries, want 4"; exit 3; fi
echo "run1-hashes $B ok"
# The exact warp-run and warpd arguments are printed as run1-launch lines, and
# the same variables are used to launch, so the receipt records what ran.
WR_ARGS="--lib $B/libwarp.so --member 0 --events --one-thread"
( i=0; while [ ! -e /dev/warp ] && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done
  if [ ! -e /dev/warp ]; then echo "run1: warpd did not attach /dev/warp"; exit 91; fi
  exec $B/warp-run $WR_ARGS -- $B/ventd "$@" ) &
VP=$!
WD_ARGS="--runmask 8 --admit-only $VP --exit-when-empty"
sudo -n $B/warpd $WD_ARGS --log "$L" --header "$H" 2>"$L.warpd.err" &
WP=$!
echo "run1-launch warp-run $WR_ARGS"
echo "run1-launch warpd $WD_ARGS"
wait $VP
VS=$?
wait $WP
WS=$?
cat "$L.warpd.err"
echo "run1-status $L ventd=$VS warpd=$WS"
# The host runner reads both statuses and decides whether the run counts; this
# script's own status only says whether warpd finished normally.
[ "$WS" -eq 0 ]
