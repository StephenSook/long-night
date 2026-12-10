#!/bin/sh
# P4 and P7 driver, run on the guest as qnxuser from the probes directory.
# Starts p4_subject (as qnxuser, then as root), reads it with p4_inspect as
# qnxuser and as root, and shows the runmask with pidin. Output: p4_p7.txt.
cd "$(dirname "$0")" || exit 2
out=p4_p7.txt
: > $out

echo "=== subject as qnxuser" >> $out
./p4_subject 25 > subj_user.txt 2>&1 &
spid=$!
sleep 3
cat subj_user.txt >> $out
echo "--- inspect as qnxuser (uid $(id -u))" >> $out
./p4_inspect $spid 2 >> $out 2>&1
echo "--- inspect as root" >> $out
sudo -n ./p4_inspect $spid 2 >> $out 2>&1
echo "--- P7 pidin -p $spid rmasks" >> $out
pidin -p $spid rmasks >> $out 2>&1
echo "--- P7 last_cpu of every thread, 5 samples as root" >> $out
sudo -n ./p4_inspect $spid 5 2>&1 | grep -E "SAMPLE|tid=" | sed -e 's/ sutime.*//' >> $out
wait $spid
echo "subject exit rc=$?" >> $out

echo "=== subject as root, inspected by qnxuser" >> $out
sudo -n ./p4_subject 8 > subj_root.txt 2>&1 &
sleep 3
rpid=$(grep '^SUBJECT' subj_root.txt | sed -e 's/^SUBJECT pid=\([0-9]*\) .*/\1/')
cat subj_root.txt >> $out
echo "--- inspect root subject $rpid as qnxuser" >> $out
./p4_inspect $rpid 1 >> $out 2>&1
echo "inspect rc=$?" >> $out
echo "--- inspect root subject $rpid as root" >> $out
sudo -n ./p4_inspect $rpid 1 >> $out 2>&1
echo "inspect rc=$?" >> $out
echo "--- P7 runmask call as root subject" >> $out
grep runmask subj_root.txt >> $out
wait
echo "done" >> $out
