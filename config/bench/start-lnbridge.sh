#!/bin/sh
# The bridge: read-only event stream on guest port 8080, CPU 2.
B=${LN_BENCH:-/tmp/ln-bench}
PATH=/usr/bin:/proc/boot:$PATH; export PATH
exec $B/bin/lnbridge --bench $B --port 8080 --prio 35 --runmask 4 2>> $B/lnbridge.err
