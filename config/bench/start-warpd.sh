#!/bin/sh
# One warpd run for the aged copy. Each start opens a fresh run: a new header,
# a new log, listed in aged.logs for lnbridge. warpd exits when its member
# leaves (--exit-when-empty); this script then exits 1, so SLM treats the end
# as a failure and restarts it, and the aged copy that depends on it
# (config/slm/longnight.xml). When SLM stops it, it stops warpd too.
# Prototype, not for real-world use.
B=/tmp/ln-bench
# This image has no date binary; busybox carries the date applet.
PATH=/usr/bin:/proc/boot; export PATH
n=$(( $(cat $B/aged.runs 2>/dev/null || echo 0) + 1 ))
echo $n > $B/aged.runs
id="bench-aged-$n-$(busybox date -u +%Y%m%dT%H%M%SZ)"
uname=$(uname -a)
printf '{"case":"table","code_sha":"%s","format":"longnight-evidence/1","guest_uname":"%s","prereg_sha":"%s","qemu_cmd":"bench","run_id":"%s","scenario":"bench-twins","seed":0,"started_utc":"%s","type":"header"}\n' \
    "$(cat $B/code_sha)" "$uname" "$(cat $B/prereg_sha)" "$id" "$(busybox date -u +%Y-%m-%dT%H:%M:%SZ)" > $B/$id.hdr
echo "$B/$id.jsonl" >> $B/aged.logs
$B/bin/warpd --runmask 8 --prio 30 --log $B/$id.jsonl --header $B/$id.hdr --exit-when-empty 2>> $B/warpd.err &
w=$!
trap 'kill -TERM $w 2>/dev/null; exit 0' TERM INT
wait $w
echo "warpd run $n exit $?" >> $B/aged.exits
exit 1
