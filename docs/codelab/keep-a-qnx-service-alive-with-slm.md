id: keep-a-qnx-service-alive-with-slm
title: Keep a QNX 8.0 service alive with SLM: start order, restart with backoff, and a test that proves it
summary: Use QNX System Launch and Monitor to start two services in order. Kill one and check that only that service restarts.
categories: Operating System, Reliability
tags: intermediate
platforms: QEMU
published: PUBLISHED-DATE
featured: false
status: draft
authors: Stephen Sookra
feedback_link: https://github.com/qnx/codelabs/issues

# Keep a QNX 8.0 service alive with SLM: start order, restart with backoff, and a test that proves it

## Overview
Duration: 2:00

You will build two small programs. `heartbeatd` writes a counter to the QNX system log once a second. `reporterd` starts after the first heartbeat and stays running when the heartbeat process dies.

System Launch and Monitor (SLM) starts the programs in the order you set. You will give it a repair rule, check that the rule brings back the heartbeat, and run the same test with the rule removed.

### What you'll need

- A QNX Everywhere license and a host with QNX SDP 8.0.
- A disposable QNX 8.0 x86_64 QEMU quickstart guest with root access.
- The guest's `slogger2`, `slog2info`, `slay`, and Python 3.

<!-- source: docs/ASSUMPTIONS.md:3 -->
<!-- source: docs/ASSUMPTIONS.md:99 -->
<!-- source: docs/ASSUMPTIONS.md:101 -->
<!-- source: research/TECH-AND-SPONSORS.md:255 -->

Negative
: Use a test guest and a separate SLM instance. Leave the guest's boot configuration and system SLM alone.

## Write the services
Duration: 6:00

Save this as `heartbeatd.c`. After the first log message, the program records its process ID (PID) in a file. Then it creates a marker so SLM can see that the program is ready.

<!-- file: heartbeatd.c -->
```c
#include <stdio.h>
#include <stdlib.h>
#include <sys/slog2.h>
#include <unistd.h>

#define LAB "/tmp/qnx-slm-lab/"

int main(void)
{
    slog2_buffer_set_config_t config = {
        .buffer_set_name = "codelab_heartbeat",
        .num_buffers = 1,
        .verbosity_level = SLOG2_INFO,
        .buffer_config = {{ .buffer_name = "ticks", .num_pages = 1 }},
    };
    slog2_buffer_t log;
    const long pid = (long)getpid();

    if (slog2_register(&config, &log, 0) == -1 ||
        slog2f(log, 0, SLOG2_INFO, "heartbeatd pid=%ld tick=0", pid) == -1) {
        perror("heartbeatd slog2");
        return EXIT_FAILURE;
    }

    FILE *starts = fopen(LAB "starts.log", "a");
    if (!starts) {
        perror("heartbeatd starts.log");
        return EXIT_FAILURE;
    }
    int written = fprintf(starts, "heartbeatd %ld\n", pid);
    if (fclose(starts) == EOF || written < 0) {
        perror("heartbeatd write start");
        return EXIT_FAILURE;
    }

    FILE *ready = fopen(LAB "heartbeat.ready", "w");
    if (!ready || fclose(ready) == EOF) {
        perror("heartbeatd heartbeat.ready");
        return EXIT_FAILURE;
    }

    for (unsigned long tick = 1; ; ++tick) {
        sleep(1);
        if (slog2f(log, 0, SLOG2_INFO, "heartbeatd pid=%ld tick=%lu", pid, tick) == -1) {
            perror("heartbeatd slog2");
            return EXIT_FAILURE;
        }
    }
}
```

Save this as `reporterd.c`. It records its PID in the same file and waits. Each program adds one line per start. You will use those lines to check start order and count restarts.

<!-- file: reporterd.c -->
```c
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

int main(void)
{
    FILE *starts = fopen("/tmp/qnx-slm-lab/starts.log", "a");
    if (!starts) {
        perror("reporterd starts.log");
        return EXIT_FAILURE;
    }

    int written = fprintf(starts, "reporterd %ld\n", (long)getpid());
    if (fclose(starts) == EOF || written < 0) {
        perror("reporterd write start");
        return EXIT_FAILURE;
    }

    for (;;) {
        pause();
    }
}
```

## Set the launch order and repair rule
Duration: 4:00

Save this as `slm.xml`.

<!-- source: probes/run_p8.sh:13 -->
<!-- source: probes/run_p8.sh:14 -->
<!-- source: probes/run_p8.sh:15 -->
<!-- source: research/sponsor/SP1-answer-key.md:32 -->
<!-- source: research/sponsor/SP1-answer-key.md:199 -->
<!-- VERIFY on guest: V1. Confirm the XML loads, wait="pathname" gates the first start, and state="stateless" leaves reporterd running through repair. -->

<!-- file: slm.xml -->
```xml
<SLM:system>
    <SLM:component name="reporterd">
        <SLM:depend state="stateless">heartbeatd</SLM:depend>
        <SLM:command>/tmp/qnx-slm-lab/reporterd</SLM:command>
    </SLM:component>
    <SLM:component name="heartbeatd">
        <SLM:command>/tmp/qnx-slm-lab/heartbeatd</SLM:command>
        <SLM:waitfor wait="pathname">/tmp/qnx-slm-lab/heartbeat.ready</SLM:waitfor>
        <SLM:repair backoff="2">restart</SLM:repair>
    </SLM:component>
</SLM:system>
```

The dependency tells SLM to start `heartbeatd` first, even though `reporterd` appears first in the file. The pathname wait holds `reporterd` until the marker appears. The stateless dependency lets `reporterd` keep running during repair. It holds no connection to the old heartbeat process.

The repair rule tells SLM to wait before it restarts `heartbeatd` after an abnormal exit. This wait is called backoff. If a restart attempt fails, SLM adds the same delay to the next wait. After a successful start, SLM resets the delay. SLM can stop retrying if the service fails too often. [QNX SLM reference](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/s/slm.html)

Positive
: Clear the ready marker before you start a new SLM instance. Use the PID and start records to check recovery.

## Build and copy the files
Duration: 4:00

Save the `test-restart.sh` block from **Test the repair rule** next to your C and XML files. On the host, load your SDP environment. Run these commands from the directory that holds the files.

<!-- dry-run: build -->
```bash
qcc -Vgcc_ntox86_64 -std=c11 -D_QNX_SOURCE -Wall -Wextra -fPIE -pie -o heartbeatd heartbeatd.c -lslog2
qcc -Vgcc_ntox86_64 -std=c11 -D_QNX_SOURCE -Wall -Wextra -fPIE -pie -o reporterd reporterd.c
```

Copy `heartbeatd`, `reporterd`, `slm.xml`, and `test-restart.sh` to a staging directory on the guest. Open a root shell on the guest. Set `staging` to the absolute path of your staging directory, then run this block.

<!-- dry-run: install -->
```sh
umask 077
mkdir /tmp/qnx-slm-lab &&
    cd /tmp/qnx-slm-lab &&
    cp "$staging"/heartbeatd "$staging"/reporterd "$staging"/slm.xml "$staging"/test-restart.sh . &&
    chmod u+x heartbeatd reporterd
```

If any command fails, stop and fix it. Keep the same root shell for the rest of the lab.

## Start the private SLM instance
Duration: 5:00

Use a private control path so your queries reach only the lab's SLM instance. Use `none` as the fallback for components without a repair rule. The explicit heartbeat rule overrides that fallback. [QNX SLM reference](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/s/slm.html)

<!-- source: docs/ASSUMPTIONS.md:99 -->
<!-- source: docs/ASSUMPTIONS.md:100 -->
<!-- source: probes/run_p8.sh:42 -->
<!-- source: probes/run_p8.sh:46 -->
<!-- VERIFY on guest: V2. Confirm -r none is accepted, the heartbeat override wins, and removing only the override uses the none fallback. -->
<!-- VERIFY on guest: V3. Confirm the private control path works and TERM to the saved background PID stops the lab instance and its children while the system SLM PID stays the same. -->
<!-- VERIFY on guest: V4. Confirm slmctl active -p PID and listall work on the private node. Confirm the filtered slog2 output shows app ticks without log timestamps. -->

<!-- dry-run: launch -->
```sh
node=/dev/slm_codelab
N=15

system_slm() {
    processes=$(pidin -f an) || return 2
    printf '%s\n' "$processes" |
        awk '$1 ~ /^[0-9]+$/ && $2 ~ /(^|\/)slm$/ { print $1 }'
}

system_pid=$(system_slm)
case $system_pid in
    ''|*[!0-9]*) echo "Expected one system SLM before the lab starts"; exit 2 ;;
esac

last_pid() {
    [ -f starts.log ] || return 1
    awk -v name="$1" '$1 == name { pid = $2 } END { print pid }' starts.log
}

active() {
    case $2 in ''|0*|*[!0-9]*) return 1 ;; esac
    listing=$(/proc/boot/slmctl -n "$node" "active -p $2") || return 1
    printf '%s\n' "$listing" | grep -Eq "^[[:space:]]*$1[[:space:]]*$"
}

start_lab() {
    [ ! -e "$node" ] || return 2
    python3 -c 'from pathlib import Path; Path("heartbeat.ready").unlink(missing_ok=True)' || return 2
    : > starts.log || return 2
    /proc/boot/slm -n "$node" -V -r none "$1" > slm.log 2>&1 &
    lab_pid=$!
    remaining=$N
    while [ "$remaining" -gt 0 ]; do
        kill -0 "$lab_pid" || return 2
        if [ -e "$node" ] && active heartbeatd "$(last_pid heartbeatd)" &&
            active reporterd "$(last_pid reporterd)"; then
            return 0
        fi
        sleep 1
        remaining=$((remaining - 1))
    done
    return 2
}

stop_lab() {
    saved_heartbeat=$(last_pid heartbeatd) || return 2
    saved_reporter=$(last_pid reporterd) || return 2
    for pid in "$saved_heartbeat" "$saved_reporter"; do
        case $pid in ''|0*|*[!0-9]*) return 2 ;; esac
    done
    kill -TERM "$lab_pid" || return 2
    wait "$lab_pid" || :
    [ ! -e "$node" ] &&
        [ "$(system_slm)" = "$system_pid" ] &&
        ! kill -0 "$saved_heartbeat" 2>/dev/null &&
        ! kill -0 "$saved_reporter" 2>/dev/null || return 2
    lab_pid=
}

show_ticks() {
    polls=$N
    while [ "$polls" -gt 0 ]; do
        ticks=$(slog2info -b codelab_heartbeat) || return 2
        if messages=$(printf '%s\n' "$ticks" |
            awk -v pid="$1" 'match($0, "heartbeatd pid=" pid " tick=[0-9]+$") {
                print substr($0, RSTART, RLENGTH)
                if ($0 ~ /tick=[1-9][0-9]*$/) running = 1
            }
            END { exit !running }'); then
            printf '%s\n' "$messages"
            return 0
        fi
        sleep 1
        polls=$((polls - 1))
    done
    return 2
}

start_lab "$PWD/slm.xml" || { cat slm.log; exit 2; }
```

<!-- dry-run: startup -->
```sh
/proc/boot/slmctl -n "$node" listall || exit 2
awk 'NR == 1 && $1 == "heartbeatd" { first = 1 }
     NR == 2 && $1 == "reporterd" { second = 1 }
     END { exit !(NR == 2 && first && second) }' starts.log || exit 2
cat starts.log
show_ticks "$(last_pid heartbeatd)"
```

Check that both components are listed and that the heartbeat start record comes first. Look for ticks from that PID.

```console
PASTE REAL OUTPUT FROM THE GUEST DRY RUN
```

## Kill the heartbeat and observe recovery
Duration: 4:00

Check that the private SLM instance owns the heartbeat PID before you send the signal. `slay` uses an unusual exit status, so check the process state directly. [QNX slay reference](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/s/slay.html)

<!-- source: research/sponsor/SP2-stack-people-contrib-risks.md:262 -->
<!-- VERIFY on guest: V5. Confirm slay -9 -m pid stops just the selected lab process and the next heartbeat PID writes a new tick. -->

<!-- dry-run: manual -->
```sh
old_pid=$(last_pid heartbeatd)
reporter_pid=$(last_pid reporterd)
active heartbeatd "$old_pid" && active reporterd "$reporter_pid" || exit 2
slay -9 -m pid "$old_pid" || :

remaining=$N
while [ "$remaining" -gt 0 ]; do
    new_pid=$(last_pid heartbeatd)
    if [ "$new_pid" != "$old_pid" ] && active heartbeatd "$new_pid"; then
        break
    fi
    sleep 1
    remaining=$((remaining - 1))
done

[ "$remaining" -gt 0 ] &&
    ! kill -0 "$old_pid" 2>/dev/null &&
    active reporterd "$reporter_pid" || exit 2
cat starts.log
show_ticks "$new_pid"
```

Look for a new heartbeat PID and a counter that starts over. Check that the reporter has kept its original PID.

```console
PASTE REAL OUTPUT FROM THE GUEST DRY RUN
```

## Test the repair rule
Duration: 7:00

Save this as `test-restart.sh`. Pass it `N`, the test deadline in seconds. The test passes if the old heartbeat is gone, a new PID is active, and the restart count increased before the deadline. It also checks that the original reporter stays active. The restart count is the number of heartbeat starts after the first one.

<!-- VERIFY on guest: V6. Confirm the shell test and monotonic clock support the green, red, green sequence. Treat a setup error or an incomplete run as a failed dry run. -->

<!-- file: test-restart.sh -->
```sh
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
```

Run the test with the repair rule in place. Start a fresh lab instance for each run so the earlier kill cannot affect the next one.

<!-- dry-run: first-green -->
```sh
stop_lab &&
    start_lab "$PWD/slm.xml" &&
    sh test-restart.sh "$N"
```

```console
PASTE REAL OUTPUT FROM THE GUEST DRY RUN
```

Make a copy of the config with only the heartbeat repair rule removed. Run the same test with that copy. The heartbeat must stay down, the reporter must stay active, and the test must exit with status 1.

<!-- source: research/sponsor/SP1-answer-key.md:199 -->
<!-- dry-run: red -->
```sh
stop_lab &&
    sed '/<SLM:repair /d' slm.xml > no-repair.xml &&
    start_lab "$PWD/no-repair.xml" || exit 2

red_status=0
sh test-restart.sh "$N" || red_status=$?
printf 'Negative control exit status %s\n' "$red_status"
[ "$red_status" -eq 1 ] || exit 2
```

```console
PASTE REAL OUTPUT FROM THE GUEST DRY RUN
```

Start with the original config again. Run the same test and check that it passes.

<!-- dry-run: restored-green -->
```sh
stop_lab &&
    start_lab "$PWD/slm.xml" &&
    sh test-restart.sh "$N"
```

```console
PASTE REAL OUTPUT FROM THE GUEST DRY RUN
```

## Clean up and try the next step
Duration: 2:00

Stop the private SLM instance. Check that the guest still has its original system SLM and that the lab services are gone.

<!-- dry-run: cleanup -->
```sh
stop_lab || exit 2
printf 'System SLM PID %s still running; lab services stopped\n' "$system_pid"
```

```console
PASTE REAL OUTPUT FROM THE GUEST DRY RUN
```

You used a dependency to set launch order, a file to check readiness, and a repair rule to bring back a stopped service. You also checked that your test catches a missing repair rule.

Next, try a session dependency for a client that has to reconnect to a fresh server. Check which PIDs change on your test guest. [QNX SLM reference](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/s/slm.html)
