#!/bin/sh
# P6 driver, run on the guest as qnxuser from the probes directory.
# 1) resmgr_attach as qnxuser (records whether it is allowed).
# 2) root servers with and without _NTO_CHF_FIXED_PRIORITY; qnxuser clients at
#    priorities 5, 15, 40, 60 read from each. Output: p6.txt.
cd "$(dirname "$0")" || exit 2
out=p6.txt
: > $out

echo "=== server as qnxuser" >> $out
./p6_resmgr server fixed /dev/warpprobe_u > srv_u.txt 2>&1 &
upid=$!
sleep 2
cat srv_u.txt >> $out
kill $upid 2>/dev/null
wait $upid 2>/dev/null

for mode in fixed plain; do
    echo "=== server as root, mode $mode" >> $out
    sudo -n ./p6_resmgr server $mode /dev/warpprobe_$mode > srv_$mode.txt 2>&1 &
    sleep 2
    cat srv_$mode.txt >> $out
    for p in 5 15 40 60; do
        ./p6_resmgr client /dev/warpprobe_$mode $p 3 >> $out 2>&1
    done
    spid=$(sed -n -e 's/^server: pid=\([0-9]*\) .*/\1/p' srv_$mode.txt)
    echo "--- stopping server pid $spid" >> $out
    sudo -n kill $spid
    wait
    ls /dev/warpprobe_$mode >> $out 2>&1
done
echo done >> $out
