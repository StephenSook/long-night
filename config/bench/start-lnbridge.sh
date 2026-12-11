#!/bin/sh
# The bridge: the panel's event stream on guest port 8080, CPU 2. Its one
# command, POST /swap-fixed, runs warpctl from beside this script; its
# forecast helper (ln_forecast.py, with forecast.py and refmodel.py) sits
# there too. SLM restarts it if it dies (config/slm/longnight.xml).
# usage: start-lnbridge.sh [BENCH_DIR] (default $LN_BENCH, else /tmp/ln-bench).
B=${1:-${LN_BENCH:-/tmp/ln-bench}}
BIN=${0%/*}
PATH=/usr/bin:/proc/boot:$PATH; export PATH
exec $BIN/lnbridge --bench $B --port 8080 --prio 35 --runmask 4 --warpctl $BIN/warpctl \
    --forecast-helper $BIN/ln_forecast.py 2>> $B/lnbridge.err
