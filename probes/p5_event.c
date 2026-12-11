/* P5 probe: can a server MsgDeliverEvent() a pulse the client registered, and
 * what happens with an unregistered one?
 *
 * Parent = client, child = server (separate processes). For each case the
 * client sends its sigevent in a message; the server replies at once, then
 * delivers the event with the saved rcvid and reports rc/errno over a pipe.
 * The client waits up to 2 s for the pulse on its own channel.
 */
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/wait.h>
#include <unistd.h>

struct req {
    struct sigevent ev;
    char label[16];
};

static void server(int chid_out, int res_out)
{
    int chid = ChannelCreate(0);
    if (write(chid_out, &chid, sizeof chid) != sizeof chid) _exit(3);
    for (int i = 0; i < 2; i++) {
        struct req q;
        int rcvid = MsgReceive(chid, &q, sizeof q, NULL);
        if (rcvid <= 0) _exit(4);
        MsgReply(rcvid, 0, NULL, 0);
        int r = MsgDeliverEvent(rcvid, &q.ev);
        int e = r == -1 ? errno : 0;
        char line[128];
        int n = snprintf(line, sizeof line, "server %s: MsgDeliverEvent rc=%d errno=%d (%s)\n", q.label, r, e,
                         e ? strerror(e) : "EOK");
        if (write(res_out, line, (size_t)n) != n) _exit(5);
    }
    _exit(0);
}

static void wait_pulse(int chid, const char *label, int want_code)
{
    struct _pulse p;
    _Uint64t to = 2000000000ULL;
    TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_RECEIVE, NULL, &to, NULL);
    int r = MsgReceivePulse(chid, &p, sizeof p, NULL);
    if (r == -1)
        printf("client %s: no pulse within 2 s (errno=%d %s)\n", label, errno, strerror(errno));
    else
        printf("client %s: pulse received code=%d value=%d (want code %d)\n", label, p.code, p.value.sival_int,
               want_code);
}

int main(void)
{
    int a[2], b[2];
    if (pipe(a) || pipe(b)) return 2;
    pid_t pid = fork();
    if (pid == 0) {
        server(a[1], b[1]);
    }
    int chid;
    if (read(a[0], &chid, sizeof chid) != sizeof chid) return 3;
    int mychid = ChannelCreate(0);
    int self = ConnectAttach(0, 0, mychid, _NTO_SIDE_CHANNEL, 0);
    int coid = ConnectAttach(0, pid, chid, _NTO_SIDE_CHANNEL, 0);
    printf("client pid=%d server pid=%d chid=%d coid=%d self_coid=%d\n", (int)getpid(), (int)pid, chid, coid, self);

    struct req q;
    memset(&q, 0, sizeof q);
    SIGEV_PULSE_INIT(&q.ev, self, SIGEV_PULSE_PRIO_INHERIT, 42, 1);
    int r = MsgRegisterEvent(&q.ev, coid);
    printf("client A: MsgRegisterEvent rc=%d errno=%d (%s)\n", r, r == -1 ? errno : 0, r == -1 ? strerror(errno) : "EOK");
    strcpy(q.label, "A-registered");
    MsgSend(coid, &q, sizeof q, NULL, 0);
    wait_pulse(mychid, "A-registered", 42);

    memset(&q, 0, sizeof q);
    SIGEV_PULSE_INIT(&q.ev, self, SIGEV_PULSE_PRIO_INHERIT, 43, 2);
    strcpy(q.label, "B-unregistered");
    MsgSend(coid, &q, sizeof q, NULL, 0);
    wait_pulse(mychid, "B-unregistered", 43);

    waitpid(pid, NULL, 0);
    char buf[512];
    ssize_t n = read(b[0], buf, sizeof buf - 1);
    if (n > 0) {
        buf[n] = 0;
        fputs(buf, stdout);
    }
    return 0;
}
