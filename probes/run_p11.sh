#!/bin/sh
# P11 driver, run on the guest as qnxuser from the folder that holds p11_hold.
# The prober runs as root (it opens the subject's /proc/<pid>/ctl for write),
# the subject as qnxuser. Prints the prober's lines, then the subject's.
cd "$(dirname "$0")" || exit 2
shm=/p11-$$
cycles=${1:-2000}
sudo -n ./p11_hold prober "$shm" "$cycles" > p11_prober.txt 2>&1 &
P=$!
i=0
while ! grep -q '^PROBER' p11_prober.txt 2>/dev/null && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done
./p11_hold subject "$shm" > p11_subject.txt 2>&1 &
S=$!
wait $P
PS=$?
wait $S
SS=$?
cat p11_prober.txt
cat p11_subject.txt
echo "prober exit $PS subject exit $SS"
