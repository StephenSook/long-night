/* P6 probe: does a resource manager built on a channel created with
 * _NTO_CHF_FIXED_PRIORITY keep its own priority while clients at other
 * priorities send to it?
 *
 *   p6_resmgr server fixed|plain <path>   resmgr at base priority 21; each read()
 *                                         returns the handler's current and base priority
 *   p6_resmgr client <path> <prio> <n>    sets its own priority, reads n times
 */
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/dispatch.h>
#include <sys/iofunc.h>
#include <sys/neutrino.h>
#include <unistd.h>

static resmgr_connect_funcs_t cfuncs;
static resmgr_io_funcs_t iofuncs;
static iofunc_attr_t attr;

static int my_read(resmgr_context_t *ctp, io_read_t *msg, RESMGR_OCB_T *ocb)
{
    int st = iofunc_read_verify(ctp, msg, ocb, NULL);
    if (st != EOK) return st;
    struct sched_param p;
    memset(&p, 0, sizeof p);
    SchedGet(0, 0, &p);
    char buf[64];
    int n = snprintf(buf, sizeof buf, "cur=%d base=%d", p.sched_curpriority, p.sched_priority);
    MsgReply(ctp->rcvid, n, buf, (size_t)n);
    return _RESMGR_NOREPLY;
}

static int server(int fixed, const char *path)
{
    unsigned flags = _NTO_CHF_DISCONNECT | _NTO_CHF_UNBLOCK | (fixed ? _NTO_CHF_FIXED_PRIORITY : 0);
    int chid = ChannelCreate(flags);
    if (chid == -1) {
        printf("server: ChannelCreate(0x%x) failed: %s\n", flags, strerror(errno));
        return 1;
    }
    dispatch_t *dpp = dispatch_create_channel(chid, 0);
    if (!dpp) {
        printf("server: dispatch_create_channel failed: %s\n", strerror(errno));
        return 1;
    }
    resmgr_attr_t ra;
    memset(&ra, 0, sizeof ra);
    ra.nparts_max = 1;
    ra.msg_max_size = 2048;
    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &cfuncs, _RESMGR_IO_NFUNCS, &iofuncs);
    iofuncs.read = my_read;
    iofunc_attr_init(&attr, S_IFNAM | 0666, NULL, NULL);
    int id = resmgr_attach(dpp, &ra, path, _FTYPE_ANY, 0, &cfuncs, &iofuncs, &attr);
    if (id == -1) {
        printf("server: resmgr_attach(%s) failed: %s\n", path, strerror(errno));
        return 1;
    }
    struct sched_param sp;
    memset(&sp, 0, sizeof sp);
    sp.sched_priority = 21;
    int r = SchedSet(0, 0, SCHED_NOCHANGE, &sp);
    printf("server: pid=%d chid=%d flags=0x%x fixed=%d path=%s set base prio 21 rc=%d\n", (int)getpid(), chid,
           flags, fixed, path, r);
    fflush(stdout);
    dispatch_context_t *ctp = dispatch_context_alloc(dpp);
    for (;;) {
        ctp = dispatch_block(ctp);
        if (!ctp) break;
        dispatch_handler(ctp);
    }
    return 0;
}

static int client(const char *path, int prio, int n)
{
    struct sched_param sp;
    memset(&sp, 0, sizeof sp);
    sp.sched_priority = prio;
    int r = SchedSet(0, 0, SCHED_NOCHANGE, &sp);
    int fd = open(path, O_RDONLY);
    if (fd < 0) {
        printf("client prio=%d: open(%s) failed: %s\n", prio, path, strerror(errno));
        return 1;
    }
    for (int i = 0; i < n; i++) {
        char buf[64] = { 0 };
        ssize_t got = read(fd, buf, sizeof buf - 1);
        struct sched_param me;
        SchedGet(0, 0, &me);
        printf("client prio=%d (setprio rc=%d, now %d): server says %s\n", prio, r, me.sched_curpriority,
               got > 0 ? buf : "(read failed)");
    }
    close(fd);
    return 0;
}

int main(int argc, char **argv)
{
    if (argc >= 4 && strcmp(argv[1], "server") == 0) return server(strcmp(argv[2], "fixed") == 0, argv[3]);
    if (argc >= 5 && strcmp(argv[1], "client") == 0) return client(argv[2], atoi(argv[3]), atoi(argv[4]));
    fprintf(stderr, "usage: p6_resmgr server fixed|plain <path> | client <path> <prio> <n>\n");
    return 2;
}
