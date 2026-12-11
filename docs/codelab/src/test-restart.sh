#!/bin/sh
set -eu
cd /tmp/qnx-slm-lab
node=/dev/slm_codelab

fail_setup() {
    printf 'ERROR: %s\n' "$1" >&2
    exit 2
}

active() {
    case $2 in ''|0*|*[!0-9]*) return 1 ;; esac
    listing=$(/proc/boot/slmctl -n "$node" "active -p $2") ||
        fail_setup "SLM query failed"
    printf '%s\n' "$listing" | awk -v name="$1" '
        NF == 1 && $1 == name { found = 1 }
        END { exit !found }
    '
}

read_starts() {
    snapshot=$(awk '
        $1 == "heartbeatd" && $2 ~ /^[1-9][0-9]*$/ { heartbeat = $2; ++hearts }
        $1 == "reporterd" && $2 ~ /^[1-9][0-9]*$/ { reporter = $2; ++reports }
        END { print heartbeat + 0, hearts + 0, reporter + 0, reports + 0 }
    ' starts.log) || fail_setup "cannot read starts.log"
    set -- $snapshot
    heartbeat_pid=$1 heartbeat_starts=$2 reporter_pid=$3 reporter_starts=$4
}

now() {
    python3 -c 'import time; print(time.monotonic_ns() // 1000000000)'
}

case ${1-} in
    ''|0*|*[!0-9]*) fail_setup "give the test a positive timeout in seconds" ;;
esac
read_starts
active heartbeatd "$heartbeat_pid" || fail_setup "heartbeatd is not active"
active reporterd "$reporter_pid" || fail_setup "reporterd is not active"
old_pid=$heartbeat_pid old_starts=$heartbeat_starts
saved_reporter=$reporter_pid saved_reports=$reporter_starts

started=$(now) || fail_setup "cannot read the clock"
deadline=$((started + $1))
# slay uses a process count as its status. Check that the old PID goes away.
slay -9 -m pid "$old_pid" || :
while :; do
    read_starts
    if [ "$reporter_pid" -ne "$saved_reporter" ] ||
       [ "$reporter_starts" -ne "$saved_reports" ] ||
       ! active reporterd "$saved_reporter"; then
        fail_setup "reporterd did not stay active"
    fi
    if ! kill -0 "$old_pid" 2>/dev/null &&
       [ "$heartbeat_pid" -ne "$old_pid" ] &&
       [ "$heartbeat_starts" -gt "$old_starts" ] &&
       active heartbeatd "$heartbeat_pid"; then
        observed=$(now) || fail_setup "cannot read the clock"
        if [ "$observed" -lt "$deadline" ]; then
            printf 'PASS: heartbeatd PID %s -> %s, restarts %s -> %s, reporterd PID %s\n' \
                "$old_pid" "$heartbeat_pid" "$((old_starts - 1))" \
                "$((heartbeat_starts - 1))" "$reporter_pid"
            exit 0
        fi
    fi
    observed=$(now) || fail_setup "cannot read the clock"
    [ "$observed" -lt "$deadline" ] || break
    sleep 1
done

if kill -0 "$old_pid" 2>/dev/null; then
    fail_setup "slay did not stop heartbeatd"
fi
if [ "$heartbeat_starts" -ne "$old_starts" ]; then
    fail_setup "heartbeatd started but did not pass the recovery check"
fi
printf 'FAIL: heartbeatd stayed down, restarts %s -> %s, reporterd PID %s\n' \
    "$((old_starts - 1))" "$((heartbeat_starts - 1))" "$reporter_pid"
exit 1
