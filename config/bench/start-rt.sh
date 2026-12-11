#!/bin/sh
# The real-time copy: the same ventd file, on the real clock, no libwarp, on
# CPU 1 (SLM gives it priority 45 FIFO). It wakes every 100 ms so its breath
# line is smooth; the wake period never moves a defect's day (ventd.c).
# The pid goes to rt.starts, and on and ventd keep it through exec.
# Prototype, not for real-world use.
B=${LN_BENCH:-/tmp/ln-bench}
PATH=/usr/bin:/proc/boot:$PATH; export PATH
echo $$ >> $B/rt.starts
exec on -R 0x2 $B/bin/ventd --defect table --period-ms 100 --breath-shm /ln-breath-rt > $B/rt.out 2>&1
