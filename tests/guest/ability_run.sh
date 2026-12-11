#!/bin/sh
# One ability run on the guest, as root: tests/guest/ability.py runs it with
# sudo. A fresh warpd admits only the launcher's pid (--admit-only, as in
# engine/guest/run1.sh), and ability_probe runs under warp-run with one thread,
# with --drop-abilities (mode drop) or without it (mode keep).
#
# usage: ability_run.sh <dir> drop|keep
# Prints the probe's lines, warp-run's own line, then
# "ability-status probe=N warpd=N mode=M". Prototype, not for real-world use.
B=$1; MODE=$2
case "$MODE" in
  drop) DROP=--drop-abilities ;;
  keep) DROP= ;;
  *) echo "usage: ability_run.sh <dir> drop|keep"; exit 2 ;;
esac
if [ -e /dev/warp ]; then echo "ability_run: /dev/warp already exists; another warpd is running"; exit 90; fi
( i=0; while [ ! -e /dev/warp ] && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done
  if [ ! -e /dev/warp ]; then echo "ability_run: warpd did not attach /dev/warp"; exit 91; fi
  exec $B/warp-run --lib $B/libwarp.so --member 0 --one-thread $DROP -- $B/ability_probe ) > $B/probe.out 2>&1 &
VP=$!
$B/warpd --runmask 8 --admit-only $VP --exit-when-empty 2> $B/warpd.err &
WP=$!
wait $VP
VS=$?
# warpd ends on its own once its member leaves. A member that never joined
# (warp-run refused to exec, say) leaves nothing for it to wait on: stop it.
i=0
while kill -0 $WP 2>/dev/null && [ $i -lt 50 ]; do sleep 0.1; i=$((i+1)); done
if kill -0 $WP 2>/dev/null; then
  echo "ability_run: warpd still up after the member ended (it never joined); stopping it"
  kill -TERM $WP
fi
wait $WP
WS=$?
cat $B/probe.out
echo "ability-status probe=$VS warpd=$WS mode=$MODE"
