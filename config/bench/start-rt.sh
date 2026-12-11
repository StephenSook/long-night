#!/bin/sh
# The real-time copy: the same ventd file, on the real clock, no libwarp, on
# CPU 1 (SLM gives it priority 45 FIFO). It wakes every 100 ms so its breath
# line is smooth; the wake period never moves a defect's day (ventd.c).
# The pid goes to rt.starts, and on and ventd keep it through exec. If it dies,
# SLM restarts it (config/slm/longnight.xml) and the new pid goes to
# rt.starts too; the aged copy is not touched.
# usage: start-rt.sh [BENCH_DIR] (default $LN_BENCH, else /tmp/ln-bench).
# Prototype, not for real-world use.
B=${1:-${LN_BENCH:-/tmp/ln-bench}}
BIN=${0%/*}
PATH=/usr/bin:/proc/boot:$PATH; export PATH
echo $$ >> $B/rt.starts
exec on -R 0x2 $BIN/ventd --defect table --period-ms 100 --breath-shm /ln-breath-rt > $B/rt.out 2>&1
