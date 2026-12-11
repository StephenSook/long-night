/* ability_probe: what a member of the aged group may and may not do.
 *
 * Runs under warp-run (libwarp preloaded, one thread) as the one process a
 * fresh warpd admits, as root, the way the bench's aged copy runs under SLM.
 * It does one thing the aged copy needs and two things it must never do, and
 * prints one line for each:
 *
 *   allowed  clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, now + 60 s) parks
 *            on warpd and wakes at exactly now + 60 s of virtual time
 *   denied   resmgr_attach on /dev/warp-impostor (a second clock authority),
 *            then again after asking procmgr_ability to allow PATHSPACE back
 *   denied   setrlimit(RLIMIT_NTHR) raising its one-thread limit to 2
 *
 * With warp-run --drop-abilities both denied calls fail with EPERM (green).
 * Without it the process is plain root and both succeed (red).
 *
 * Exit 0: the allowed call worked and every denied call failed with EPERM.
 * Exit 1: a denied call was not refused with EPERM.
 * Exit 2: the allowed call did not work.
 *
 * Development and test tool, prototype, not for real-world use.
 */
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/dispatch.h>
#include <sys/iofunc.h>
#include <sys/procmgr.h>
#include <sys/resource.h>
#include <time.h>
#include <unistd.h>

#define IMPOSTOR "/dev/warp-impostor"

static unsigned long long ns(const struct timespec *t)
{
    return (unsigned long long)t->tv_sec * 1000000000ULL + (unsigned long long)t->tv_nsec;
}

/* 0 if resmgr_attach on IMPOSTOR worked (and was undone), else its errno. */
static int try_attach(void)
{
    dispatch_t *dpp = dispatch_create();
    if (dpp == NULL) return errno;
    resmgr_connect_funcs_t cf;
    resmgr_io_funcs_t io;
    iofunc_attr_t attr;
    resmgr_attr_t ra;
    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &cf, _RESMGR_IO_NFUNCS, &io);
    iofunc_attr_init(&attr, S_IFNAM | 0600, NULL, NULL);
    memset(&ra, 0, sizeof ra);
    int id = resmgr_attach(dpp, &ra, IMPOSTOR, _FTYPE_ANY, 0, &cf, &io, &attr);
    int e = id == -1 ? errno : 0;
    if (id != -1) resmgr_detach(dpp, id, 0);
    dispatch_destroy(dpp);
    return e;
}

static int report(const char *what, int err)
{
    printf("denied   %s: %s\n", what, err == EPERM ? "refused with EPERM" : err == 0 ? "NOT REFUSED (it worked)"
                                                                                       : strerror(err));
    return err == EPERM;
}

int main(void)
{
    printf("ability_probe: uid %d euid %d\n", (int)getuid(), (int)geteuid());

    struct timespec a, b;
    int ok_allowed = 0;
    if (clock_gettime(CLOCK_MONOTONIC, &a) == 0) {
        struct timespec until = a;
        until.tv_sec += 60;
        int r;
        while ((r = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &until, NULL)) == EINTR) {
        }
        if (r == 0 && clock_gettime(CLOCK_MONOTONIC, &b) == 0) ok_allowed = ns(&b) - ns(&a) == 60000000000ULL;
        printf("allowed  clock_nanosleep through warpd: %s (woke %llu ns after it asked, want 60000000000)\n",
               ok_allowed ? "worked" : "FAILED", r == 0 ? ns(&b) - ns(&a) : 0ULL);
    } else {
        printf("allowed  clock_gettime: FAILED: %s\n", strerror(errno));
    }

    int denied = 1;
    denied &= report("resmgr_attach " IMPOSTOR, try_attach());
    int re = procmgr_ability(0, PROCMGR_ADN_ROOT | PROCMGR_AOP_ALLOW | PROCMGR_AID_PATHSPACE, PROCMGR_AID_EOL);
    printf("asked    procmgr_ability to allow PATHSPACE again: %s\n", re == EOK ? "call returned EOK" : strerror(re));
    denied &= report("resmgr_attach " IMPOSTOR " after that", try_attach());
    struct rlimit up = {2, 2};
    denied &= report("setrlimit(RLIMIT_NTHR) to 2", setrlimit(RLIMIT_NTHR, &up) == 0 ? 0 : errno);

    if (!ok_allowed) return 2;
    return denied ? 0 : 1;
}
