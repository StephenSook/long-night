#!/bin/sh
# The aged copy and its own warpd run, started together the way the counted
# runs start them (engine/guest/run1.sh): ventd starts from a launcher subshell
# that waits for /dev/warp and execs warp-run, then ventd, so ventd keeps the
# subshell's pid, and warpd admits only that one process (--admit-only): no
# other process, not even a child of ventd, can join the run or write to its
# log. warp-run gives ventd one thread (--one-thread) and denies and locks the
# abilities it never needs (--drop-abilities). Each start opens a fresh run: a
# new header and a new log, listed in aged.logs for lnbridge; ventd's pid goes
# to aged.starts.
#
# The build: the faulty ventd, or ventd-fixed once `warpctl swap-fixed` (the
# F key) has asked warpd for it. warpd writes that choice to aged.next in the
# bench's root-only state folder, /root/.ln-<bench folder name> (the bench
# folder itself may be writable by other users), and this script reads it only
# here, at the next start: a running copy is never touched.
#
# How a run ends:
#   ventd exit 3 (the planted failure) or 86 (WARP LOST: warpd was lost)
#       the script exits 1, so SLM restarts this component
#       (config/slm/longnight.xml) with a fresh run
#   ventd exit 0 (the fixed build reached its horizon)
#       a pass: the script stays up and nothing is restarted
#   anything else (a launch that could not exec, a crash)
#       recorded as "not the planted failure"; the script stays up, so SLM
#       does not restart a broken launch over and over (bench.py stops on it)
# When SLM or the bench stops this component, it stops ventd and warpd and
# records the run as stopped by bench.
#
# usage: start-aged.sh [BENCH_DIR] (default $LN_BENCH, else /tmp/ln-bench).
# The programs sit beside this script. Prototype, not for real-world use.
B=${1:-${LN_BENCH:-/tmp/ln-bench}}
BIN=${0%/*}
# This image has no date binary; busybox carries the date applet.
PATH=/usr/bin:/proc/boot:$PATH; export PATH
WARP=${LN_WARP_PATH:-/dev/warp} # host tests point this at a stand-in file
S=${LN_STATE:-/root/.ln-${B##*/}} # root-only state; host tests point this elsewhere
n=$(( $(cat $B/aged.runs 2>/dev/null || echo 0) + 1 ))
echo $n > $B/aged.runs
if [ "$(cat $S/aged.next 2>/dev/null)" = fixed ]; then
    build=fixed; VENTD=$BIN/ventd-fixed; CASE=none; SCENARIO=fixed
else
    build=faulty; VENTD=$BIN/ventd; CASE=table; SCENARIO=bench-twins
fi
id="bench-aged-$n-$(busybox date -u +%Y%m%dT%H%M%SZ)"
printf '{"case":"%s","code_sha":"%s","format":"longnight-evidence/1","guest_uname":"%s","prereg_sha":"%s","qemu_cmd":"bench","run_id":"%s","scenario":"%s","seed":0,"started_utc":"%s","type":"header"}\n' \
    "$CASE" "$(cat $B/code_sha)" "$(uname -a)" "$(cat $B/prereg_sha)" "$id" "$SCENARIO" \
    "$(busybox date -u +%Y-%m-%dT%H:%M:%SZ)" > $B/$id.hdr
echo "$B/$id.jsonl" >> $B/aged.logs
echo "aged run $n build $build" >> $B/aged.builds
rm -f /dev/shmem/ln-breath-aged
( i=0; while [ ! -e $WARP ] && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done
  if [ ! -e $WARP ]; then echo "start-aged: warpd did not attach $WARP"; exit 91; fi
  exec $BIN/warp-run --lib $BIN/libwarp.so --member 0 --runmask 8 --prio 10 --events --one-thread --drop-abilities -- \
      $VENTD --defect table --period-ms 60000 --breath-shm /ln-breath-aged ) >> $B/aged.out 2>&1 &
v=$!
echo $v >> $B/aged.starts
$BIN/warpd --runmask 8 --prio 30 --admit-only $v --exit-when-empty --next-build $S/aged.next \
    --log $B/$id.jsonl --header $B/$id.hdr 2>> $B/warpd.err &
w=$!
trap 'echo "warpd run $n stopped by bench" >> $B/aged.exits; echo "ventd-aged pid $v stopped by bench" >> $B/aged.exits; kill -TERM $v $w 2>/dev/null; exit 0' TERM INT
wait $v
s=$?
# warpd ends on its own once its member leaves. A member that never joined
# leaves it nothing to wait for, so it is stopped after a bounded wait, and
# that run is recorded as a forced stop: its footer is not a result.
i=0
forced=0
while kill -0 $w 2>/dev/null && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done
if kill -0 $w 2>/dev/null; then kill -TERM $w; forced=1; fi
wait $w
ws=$?
# bench.py touches $B/teardown before it stops SLM: a run that ends after
# that was stopped by the bench, its footer is not a result, and it must not
# be restarted.
if [ -e $B/teardown ]; then
    echo "warpd run $n stopped by bench" >> $B/aged.exits
    echo "ventd-aged pid $v stopped by bench" >> $B/aged.exits
    exit 0
fi
if [ $forced -eq 1 ]; then
    echo "warpd run $n forced stop" >> $B/aged.exits
else
    echo "warpd run $n exit $ws" >> $B/aged.exits
fi
case $s in
3|86)
    echo "ventd-aged pid $v exit $s" >> $B/aged.exits
    exit 1 ;;
0)
    echo "ventd-aged pid $v exit 0" >> $B/aged.exits ;;
*)
    echo "ventd-aged pid $v exit $s: not the planted failure" >> $B/aged.exits ;;
esac
exec sleep 1000000
