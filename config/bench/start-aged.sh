#!/bin/sh
# The aged copy: ventd under libwarp, one thread, member 0 of the warpd run
# that start-warpd.sh opened (SLM starts this only once /dev/warp exists).
# warp-run execs ventd, so the pid written to aged.starts is ventd's own.
# After ventd exits this script stays up: SLM restarts a dependent only if it
# is still running when its prerequisite restarts, so it parks here until
# warpd-aged's restart stops it and starts it again. Any other end than the
# planted failure (exit 3) ends the script with status 1. Prototype.
B=${LN_BENCH:-/tmp/ln-bench}
PATH=/usr/bin:/proc/boot:$PATH; export PATH
$B/bin/warp-run --lib $B/bin/libwarp.so --member 0 --runmask 8 --prio 10 --events --one-thread -- \
    $B/bin/ventd --defect table --period-ms 60000 --breath-shm /ln-breath-aged > $B/aged.out 2>&1 &
v=$!
echo $v >> $B/aged.starts
trap 'echo "ventd-aged pid $v stopped by bench" >> $B/aged.exits; kill -TERM $v 2>/dev/null; exit 0' TERM INT
wait $v
s=$?
if [ $s -ne 3 ] && [ ! -e $B/teardown ]; then
    # Not the planted failure: a launch that could not exec, a crash, a
    # signal. End loudly; parking here would hold the bench still with
    # nothing for SLM to restart.
    echo "ventd-aged pid $v exit $s: not the planted failure" >> $B/aged.exits
    exit 1
fi
echo "ventd-aged pid $v exit $s" >> $B/aged.exits
exec sleep 1000000
