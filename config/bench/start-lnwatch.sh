#!/bin/sh
# The watchdog: a private pulse timer, its beat file in the bench folder, CPU 0.
B=/tmp/ln-bench
PATH=/usr/bin:/proc/boot; export PATH
exec $B/bin/lnwatch --beat $B/lnwatch.beat --prio 50 --runmask 1 2>> $B/lnwatch.err
