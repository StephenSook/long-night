#!/bin/sh
# The bridge: the panel's event stream on guest port 8080, CPU 2. Its one
# command, POST /swap-fixed, runs warpctl from beside this script; it is taken
# only from the host's forward and with the bench's secret token, which the
# bench keeps in its root-only state folder, /root/.ln-<bench folder name>
# (no token file: F is refused). The forecast helper (ln_forecast.py, with
# forecast.py and refmodel.py) sits beside this script too. SLM restarts the
# bridge if it dies (config/slm/longnight.xml).
# usage: start-lnbridge.sh [BENCH_DIR] (default $LN_BENCH, else /tmp/ln-bench).
B=${1:-${LN_BENCH:-/tmp/ln-bench}}
BIN=${0%/*}
PATH=/usr/bin:/proc/boot:$PATH; export PATH
KEY=/root/.ln-${B##*/}/swap-token
exec $BIN/lnbridge --bench $B --port 8080 --prio 35 --runmask 4 --warpctl $BIN/warpctl \
    --forecast-helper $BIN/ln_forecast.py --swap-token-file $KEY 2>> $B/lnbridge.err
