/* P4 / P7 probe: read another process's thread states, timeouts, CPU time and timers.
 *
 * Opens /proc/<pid>/ctl and /proc/<pid>/as read-only (reports both), then uses
 * DCMD_PROC_INFO, DCMD_PROC_TIDSTATUS and DCMD_PROC_TIMERS. Samples twice,
 * 1 s apart, so CPU time (sutime) changes and last_cpu are visible.
 *
 * Usage: p4_inspect <pid> [samples]
 */
#include <devctl.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/procfs.h>
#include <sys/states.h>
#include <unistd.h>

static const char *state_name(unsigned s)
{
    static const char *n[] = { "DEAD", "RUNNING", "READY", "STOPPED", "SEND", "RECEIVE", "REPLY",
        "MQ_SEND", "MQ_RECEIVE", "WAITPAGE", "SIGSUSPEND", "SIGWAITINFO", "NANOSLEEP", "MUTEX",
        "CONDVAR", "JOIN", "INTR", "SEM", "WAITCTX", "RWLOCK_READ", "RWLOCK_WRITE", "BARRIER", "PIPE" };
    return s < sizeof n / sizeof n[0] ? n[s] : "?";
}

static int open_proc(int pid)
{
    char path[64];
    int fd = -1;
    const char *which[] = { "ctl", "as" };
    for (int i = 0; i < 2; i++) {
        snprintf(path, sizeof path, "/proc/%d/%s", pid, which[i]);
        int f = open(path, O_RDONLY);
        printf("OPEN %s O_RDONLY -> %s\n", path, f >= 0 ? "ok" : strerror(errno));
        if (f >= 0 && fd < 0) fd = f;
        else if (f >= 0) close(f);
    }
    return fd;
}

int main(int argc, char **argv)
{
    if (argc < 2) {
        fprintf(stderr, "usage: p4_inspect <pid> [samples]\n");
        return 2;
    }
    int pid = atoi(argv[1]);
    int samples = argc > 2 ? atoi(argv[2]) : 2;
    printf("INSPECTOR uid=%d euid=%d pid=%d target=%d\n", (int)getuid(), (int)geteuid(), (int)getpid(), pid);
    int fd = open_proc(pid);
    if (fd < 0) {
        printf("RESULT cannot open target\n");
        return 1;
    }

    procfs_info info;
    memset(&info, 0, sizeof info);
    int r = devctl(fd, DCMD_PROC_INFO, &info, sizeof info, NULL);
    printf("DCMD_PROC_INFO rc=%d (%s) num_threads=%u uid=%d\n", r, r ? strerror(r) : "EOK",
           (unsigned)info.num_threads, (int)info.uid);

    for (int s = 0; s < samples; s++) {
        if (s) sleep(1);
        printf("SAMPLE %d\n", s);
        procfs_status st;
        memset(&st, 0, sizeof st);
        st.tid = 1;
        for (;;) {
            r = devctl(fd, DCMD_PROC_TIDSTATUS, &st, sizeof st, NULL);
            if (r != EOK) {
                if (r != ESRCH) printf("DCMD_PROC_TIDSTATUS rc=%d (%s)\n", r, strerror(r));
                break;
            }
            printf("  tid=%d state=%s timeout=0x%08x active=%d own_state_bit=%d prio=%u real_prio=%u "
                   "last_cpu=%u sutime_ns=%llu since_block_ns=%llu",
                   (int)st.tid, state_name(st.state), st.timeout, (st.timeout & _NTO_TIMEOUT_ACTIVE) ? 1 : 0,
                   (st.state < STATE_TIMEOUT_MAX && (st.timeout & (1u << st.state))) ? 1 : 0,
                   st.priority, st.real_priority, st.last_cpu,
                   (unsigned long long)st.sutime, (unsigned long long)st.nsec_since_block);
            if (st.state == STATE_REPLY || st.state == STATE_SEND)
                printf(" blocked.connect{pid=%d chid=%d coid=%d scoid=%d}", (int)st.blocked.connect.pid,
                       st.blocked.connect.chid, st.blocked.connect.coid, st.blocked.connect.scoid);
            if (st.state == STATE_SEM || st.state == STATE_CONDVAR || st.state == STATE_MUTEX)
                printf(" blocked.sync{id=%lld sync=%#llx}", (long long)st.blocked.sync.id,
                       (unsigned long long)st.blocked.sync.sync);
            if (st.state == STATE_RECEIVE)
                printf(" blocked.channel{chid=%d}", st.blocked.channel.chid);
            printf("\n");
            st.tid++;
        }
    }

    procfs_timer timers[16];
    int n = 0;
    memset(timers, 0, sizeof timers);
    r = devctl(fd, DCMD_PROC_TIMERS, timers, sizeof timers, &n);
    printf("DCMD_PROC_TIMERS rc=%d (%s) count=%d\n", r, r ? strerror(r) : "EOK", n);
    for (int i = 0; r == EOK && i < n && i < 16; i++)
        printf("  timer id=%d info{clockid=%d flags=0x%x active=%d tid=%d notify=%d itime.nsec=%llu interval_nsec=%llu "
               "otime.nsec=%llu} info32{clockid=%d flags=0x%x itime.nsec=%llu otime.nsec=%llu}\n",
               (int)timers[i].id, (int)timers[i].info.clockid, timers[i].info.flags,
               (timers[i].info.flags & _NTO_TI_ACTIVE) ? 1 : 0, timers[i].info.tid,
               timers[i].info.notify, (unsigned long long)timers[i].info.itime.nsec,
               (unsigned long long)timers[i].info.itime.interval_nsec,
               (unsigned long long)timers[i].info.otime.nsec, (int)timers[i].__info32.clockid,
               timers[i].__info32.flags, (unsigned long long)timers[i].__info32.itime.nsec,
               (unsigned long long)timers[i].__info32.otime.nsec);
    close(fd);
    return 0;
}
