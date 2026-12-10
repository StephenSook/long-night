/* P9 probe: cost of one park/reply cycle (client MsgSend, server MsgReply at once).
 *
 * Two processes (fork). Prints the total wall time of N cycles measured by the
 * client with CLOCK_MONOTONIC. The numbers it prints are timing of QNX
 * components: they stay in .private/ only and are never published (QNX
 * licence 4.6(i)).
 *
 * Usage: p9_pingpong [cycles]
 */
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static long long now_ns(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (long long)t.tv_sec * 1000000000LL + t.tv_nsec;
}

int main(int argc, char **argv)
{
    long n = argc > 1 ? atol(argv[1]) : 100000;
    int pfd[2];
    if (pipe(pfd)) return 2;
    pid_t pid = fork();
    if (pid == 0) {
        int chid = ChannelCreate(0);
        if (write(pfd[1], &chid, sizeof chid) != sizeof chid) _exit(3);
        for (;;) {
            long long msg;
            int rcvid = MsgReceive(chid, &msg, sizeof msg, NULL);
            if (rcvid <= 0) continue;
            MsgReply(rcvid, 0, &msg, sizeof msg);
            if (msg < 0) _exit(0);
        }
    }
    int chid;
    if (read(pfd[0], &chid, sizeof chid) != sizeof chid) return 4;
    int coid = ConnectAttach(0, pid, chid, _NTO_SIDE_CHANNEL, 0);
    long long m = 1, r;
    for (int i = 0; i < 1000; i++) MsgSend(coid, &m, sizeof m, &r, sizeof r);
    long long t0 = now_ns();
    long fails = 0;
    for (long i = 0; i < n; i++)
        if (MsgSend(coid, &m, sizeof m, &r, sizeof r) == -1) fails++;
    long long t1 = now_ns();
    m = -1;
    MsgSend(coid, &m, sizeof m, &r, sizeof r);
    waitpid(pid, NULL, 0);
    double per = (double)(t1 - t0) / (double)n;
    printf("cycles=%ld fails=%ld total_ns=%lld per_cycle_ns=%.1f\n", n, fails, t1 - t0, per);
    return fails ? 1 : 0;
}
