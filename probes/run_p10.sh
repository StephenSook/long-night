#!/bin/sh
# P10 driver, run on the guest as qnxuser from the probes directory.
# Part 1: a program preloaded with libp3count.so and a +100 day clock offset
# writes a slog2 line; slog2info shows which time the line carries.
# Part 2: read-only shared page through shm_create_handle. Output: p10.txt.
# The guest image has no `date`, so real time comes from python3 (not preloaded).
cd "$(dirname "$0")" || exit 2
out=p10.txt
: > $out
tag=marker$$
realnow() { python3 -c 'import time; t=time.time(); print("%.3f %s UTC" % (t, time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(t))))'; }
echo "=== real time before: $(realnow)" >> $out
P3_FAKE_OFFSET_S=8640000 LD_PRELOAD=$(pwd)/libp3count.so ./p10_slog $tag >> $out 2>&1
echo "p10_slog rc=$?" >> $out
echo "=== real time after: $(realnow)" >> $out
echo "=== slog2info -f (epoch seconds) lines with $tag" >> $out
slog2info -f 2>&1 | grep "$tag" >> $out
echo "=== slog2info -f g (UTC) lines with $tag" >> $out
slog2info -f g 2>&1 | grep "$tag" >> $out
echo "=== part 2: shm_create_handle" >> $out
./p10_shm >> $out 2>&1
echo "p10_shm rc=$?" >> $out
echo done >> $out
