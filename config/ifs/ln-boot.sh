#!/bin/sh
# Our boot image's bench, started once at boot by the system SLM
# (config/ifs/slm-ln.xml). It makes a fresh bench folder, writes the commit the
# image was built from (from /proc/boot/ln-image.txt) for the aged runs'
# headers, and starts our own SLM instance on /proc/boot/longnight-boot.xml.
# slm puts itself in the background once its node exists, so this script
# ends there. tests/guest/bench.py stops this bench before it starts its own.
# Prototype, not for real-world use.
B=/tmp/ln-boot
PATH=/usr/bin:/proc/boot:$PATH; export PATH
rm -rf $B
mkdir -p $B
# The boot bench's root-only state folder (the F key's build choice). No swap
# token is made at boot, so the boot bench's F key is refused until an
# operator installs one there.
S=/root/.ln-ln-boot
mkdir -p -m 700 $S
chmod 700 $S
for f in aged.next swap-token; do rm -f $S/$f; done
sed -n 's/^code_sha //p' /proc/boot/ln-image.txt > $B/code_sha
sed -n 's/^prereg_sha //p' /proc/boot/ln-image.txt > $B/prereg_sha
rm -f /dev/shmem/ln-breath-rt /dev/shmem/ln-breath-aged
exec /proc/boot/slm -n /dev/slm_lnboot /proc/boot/longnight-boot.xml > $B/slm.log 2>&1
