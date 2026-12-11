#!/bin/sh
# One wrapper test on the QNX guest: a fresh warpd, then wraptest <case> as
# its only member, preloading the given library (libwarp.so or a mutant).
# usage: cover1.sh <library> <case>
# Pushed to /tmp/ln/ by tests/guest/coverage.py.
B=/tmp/ln
if [ -e /dev/warp ]; then echo "cover1: /dev/warp already exists; another warpd is running"; exit 90; fi
sudo -n $B/warpd --runmask 8 --exit-when-empty 2>$B/cover1.err &
WP=$!
i=0
while [ ! -e /dev/warp ] && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done
if [ ! -e /dev/warp ]; then echo "cover1: warpd did not attach /dev/warp"; exit 91; fi
$B/warp-run --lib "$1" --member 0 -- $B/wraptest "$2"
echo "wraptest exit $?"
wait $WP
