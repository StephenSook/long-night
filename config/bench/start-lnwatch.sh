#!/bin/sh
# The watchdog: a private pulse timer, its beat file in the bench folder, CPU 0.
# It reads both twins' heartbeat rings (engine/lnwatch/main.cpp). SLM restarts
# it if it dies (config/slm/longnight.xml).
# usage: start-lnwatch.sh [BENCH_DIR] (default $LN_BENCH, else /tmp/ln-bench).
B=${1:-${LN_BENCH:-/tmp/ln-bench}}
BIN=${0%/*}
PATH=/usr/bin:/proc/boot:$PATH; export PATH
exec $BIN/lnwatch --beat $B/lnwatch.beat --prio 50 --runmask 1 2>> $B/lnwatch.err
