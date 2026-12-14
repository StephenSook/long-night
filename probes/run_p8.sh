#!/bin/sh
# P8 driver, run on the guest as qnxuser from the probes directory.
# Starts a second slm with its own interface (/dev/slm_probe) and a one-component
# config, kills the component, checks it is restarted, then stops only what it
# started. The system slm and its components are not touched. Output: p8.txt.
cd "$(dirname "$0")" || exit 2
here=$(pwd)
out=p8.txt
starts=$here/p8_starts.txt
# From `pidin -p slm -f aA` rows on stdin (a pid and its arguments), the pid of
# the root SLM this script starts: only the one on the node /dev/slm_probe,
# never another SLM on the guest. slm leaves its launcher, so $! is not its pid.
probe_slm() {
    grep -E " -n /dev/slm_probe( |\$)" | sed -e 's/^ *\([0-9]*\) .*/\1/'
}
: > $out
: > $starts
cat > p8.xml <<EOF
<SLM:system>
  <SLM:component name="warp-victim">
    <SLM:command>$here/p8_victim</SLM:command>
    <SLM:args>$starts</SLM:args>
  </SLM:component>
</SLM:system>
EOF

echo "=== system slm" >> $out
sudo -n pidin -f an | grep -E "slm" >> $out
ls -l /dev/slm >> $out 2>&1
sysslm=$(sudo -n pidin -f an | grep "proc/boot/slm" | sed -e 's/^ *\([0-9]*\) .*/\1/' | head -1)
echo "system slm pid: $sysslm" >> $out

echo "=== second slm as qnxuser" >> $out
/proc/boot/slm -n /dev/slm_probe_u -V p8.xml > slm_u.txt 2>&1 &
upid=$!
sleep 3
cat slm_u.txt >> $out
ls -l /dev/slm_probe_u >> $out 2>&1
kill $upid 2>/dev/null
sleep 1
for v in $(pidin -f an | grep p8_victim | sed -e 's/^ *\([0-9]*\) .*/\1/'); do kill $v; echo "killed qnxuser victim $v" >> $out; done
wait $upid 2>/dev/null
echo "starts after qnxuser attempt:" >> $out
cat $starts >> $out
: > $starts

echo "=== second slm as root" >> $out
sudo -n /proc/boot/slm -n /dev/slm_probe -V p8.xml > slm_r.txt 2>&1 &
sleep 4
cat slm_r.txt >> $out
ls -l /dev/slm_probe >> $out 2>&1
sudo -n /proc/boot/slmctl -n /dev/slm_probe listall >> $out 2>&1
echo "starts before kill:" >> $out
cat $starts >> $out
v1=$(sed -n -e 's/^started pid=\([0-9]*\) .*/\1/p' $starts | tail -1)
echo "killing victim $v1 with SIGKILL" >> $out
sudo -n kill -9 $v1
sleep 4
echo "starts after kill:" >> $out
cat $starts >> $out
sudo -n /proc/boot/slmctl -n /dev/slm_probe listall >> $out 2>&1

echo "=== cleanup" >> $out
ourslm=$(sudo -n pidin -p slm -f aA | probe_slm)
echo "our slm pid(s): $ourslm" >> $out
for p in $ourslm; do sudo -n kill $p; done
sleep 2
for v in $(sudo -n pidin -f an | grep p8_victim | sed -e 's/^ *\([0-9]*\) .*/\1/'); do sudo -n kill $v; echo "killed leftover victim $v" >> $out; done
wait
sudo -n pidin -f an | grep -E "slm|p8_victim" >> $out
ls -l /dev/slm_probe >> $out 2>&1
echo done >> $out
