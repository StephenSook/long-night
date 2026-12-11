/* warp-run: start one member of the aged group.
 *
 * Pins the program to the aged CPU with a runmask that its threads and
 * children inherit, gives it an explicit priority, preloads libwarp.so and
 * (with --events) points its standard output at /dev/warp so each line it
 * prints becomes an event stamped with the virtual instant. With
 * --one-thread it sets the process thread limit (RLIMIT_NTHR, soft and hard)
 * to 1, so the program cannot start a second thread: warpd's quiescence proof
 * holds for one thread per member, and counted runs use this. Then it execs
 * the program unchanged; the limit survives exec and an unprivileged program
 * cannot raise it again.
 *
 * With --drop-abilities, just before exec it denies and locks, for root and
 * non-root alike, the QNX process-manager abilities the aged group has no use
 * for (procmgr_ability): among them PATHSPACE (so the program cannot attach a
 * name of its own, such as a second /dev/warp), RLIMIT (so even as root it
 * cannot lift its thread limit), CLOCKSET, PRIORITY, SPAWN, FORK and SETUID.
 * Opening /dev/warp, messages to warpd and shared memory need none of them.
 * It then checks the effect and refuses to exec unless resmgr_attach on a
 * probe path fails with EPERM (and, with --one-thread, raising the thread
 * limit fails with EPERM too), and prints one line saying so. The denials
 * are inherited through exec (PROCMGR_AOP_INHERIT_YES); tests/guest/ability.py
 * checks them again from inside the exec'd program, red and green.
 *
 * Usage: warp-run --lib PATH [--member N] [--runmask HEX] [--prio N] [--events] [--one-thread]
 *                 [--drop-abilities] -- program [args...]
 *
 * Development and test tool, prototype, not for real-world use.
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
#include <sys/procmgr.h>
#include <sys/resource.h>
#include <unistd.h>

#include "../include/warp_proto.h"

static void usage(void)
{
    fprintf(stderr, "usage: warp-run --lib PATH [--member N] [--runmask HEX] [--prio N] [--events] [--one-thread] "
                    "[--drop-abilities] -- program [args...]\n");
    exit(2);
}

#define PROBE_PATH "/dev/warp-ability-probe"

/* Denies and locks the abilities the aged group never needs, then checks the
 * effect: a process manager that accepted the call but changed nothing must
 * not pass. Returns 0 when every check saw EPERM, else 1 (nothing is exec'd). */
static int drop_abilities(int one_thread)
{
    /* INHERIT_YES: exec is a spawn on QNX, and without it the program would start
     * with the abilities back (seen on QNX 8.0: tests/guest/ability.py). */
    const unsigned deny =
        PROCMGR_ADN_ROOT | PROCMGR_ADN_NONROOT | PROCMGR_AOP_DENY | PROCMGR_AOP_LOCK | PROCMGR_AOP_INHERIT_YES;
    int r = procmgr_ability(0, deny | PROCMGR_AID_PATHSPACE, deny | PROCMGR_AID_SETUID, deny | PROCMGR_AID_SETGID,
                            deny | PROCMGR_AID_SPAWN_SETUID, deny | PROCMGR_AID_SPAWN_SETGID,
                            deny | PROCMGR_AID_FORK, deny | PROCMGR_AID_MEM_PHYS, deny | PROCMGR_AID_MEM_SPECIAL,
                            deny | PROCMGR_AID_IO, deny | PROCMGR_AID_INTERRUPT, deny | PROCMGR_AID_REBOOT,
                            deny | PROCMGR_AID_CHROOT, deny | PROCMGR_AID_CLOCKSET, deny | PROCMGR_AID_RLIMIT_PEER,
                            deny | PROCMGR_AID_MOUNTIFS, deny | PROCMGR_AID_XPROCESS_DEBUG,
                            deny | PROCMGR_AID_XPROCESS_MEM_READ, deny | PROCMGR_AID_TRACE, deny | PROCMGR_AID_CONFSET,
                            deny | PROCMGR_AID_ABLE_CREATE, deny | PROCMGR_AID_RLIMIT, deny | PROCMGR_AID_PRIORITY,
                            PROCMGR_AID_EOL);
    if (r != EOK) {
        fprintf(stderr, "warp-run: procmgr_ability failed: %s\n", strerror(r));
        return 1;
    }
    /* Effect check 1: attaching a path name needs PATHSPACE. */
    dispatch_t *dpp = dispatch_create();
    if (dpp == NULL) {
        fprintf(stderr, "warp-run: dispatch_create: %s\n", strerror(errno));
        return 1;
    }
    resmgr_connect_funcs_t cf;
    resmgr_io_funcs_t io;
    iofunc_attr_t attr;
    resmgr_attr_t ra;
    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &cf, _RESMGR_IO_NFUNCS, &io);
    iofunc_attr_init(&attr, S_IFNAM | 0600, NULL, NULL);
    memset(&ra, 0, sizeof ra);
    int id = resmgr_attach(dpp, &ra, PROBE_PATH, _FTYPE_ANY, 0, &cf, &io, &attr);
    int e = errno;
    if (id != -1) {
        resmgr_detach(dpp, id, 0);
        dispatch_destroy(dpp);
        fprintf(stderr, "warp-run: abilities NOT dropped: resmgr_attach %s still works\n", PROBE_PATH);
        return 1;
    }
    dispatch_destroy(dpp);
    if (e != EPERM) {
        fprintf(stderr, "warp-run: resmgr_attach %s failed with %s, not EPERM\n", PROBE_PATH, strerror(e));
        return 1;
    }
    /* Effect check 2: raising the hard thread limit needs RLIMIT. */
    if (one_thread) {
        struct rlimit up = {2, 2};
        if (setrlimit(RLIMIT_NTHR, &up) == 0 || errno != EPERM) {
            fprintf(stderr, "warp-run: abilities NOT dropped: raising the thread limit did not fail with EPERM\n");
            return 1;
        }
    }
    fprintf(stderr, "warp-run: abilities dropped and locked (uid %d): resmgr_attach %s refused with EPERM%s\n",
            (int)getuid(), PROBE_PATH, one_thread ? "; raising the thread limit refused with EPERM" : "");
    return 0;
}

int main(int argc, char **argv)
{
    const char *lib = NULL, *member = NULL;
    unsigned runmask = 0x8; /* CPU 3 (probe P7) */
    int prio = 10, events = 0, one_thread = 0, drop = 0, i = 1;
    for (; i < argc; i++) {
        if (strcmp(argv[i], "--") == 0) {
            i++;
            break;
        }
        if (i + 1 < argc && strcmp(argv[i], "--lib") == 0) lib = argv[++i];
        else if (i + 1 < argc && strcmp(argv[i], "--member") == 0) member = argv[++i];
        else if (i + 1 < argc && strcmp(argv[i], "--runmask") == 0) runmask = (unsigned)strtoul(argv[++i], NULL, 16);
        else if (i + 1 < argc && strcmp(argv[i], "--prio") == 0) prio = atoi(argv[++i]);
        else if (strcmp(argv[i], "--events") == 0) events = 1;
        else if (strcmp(argv[i], "--one-thread") == 0) one_thread = 1;
        else if (strcmp(argv[i], "--drop-abilities") == 0) drop = 1;
        else usage();
    }
    if (lib == NULL || i >= argc) usage();

    if (runmask != 0) {
        struct {
            int size;
            unsigned run[1];
            unsigned inherit[1];
        } rm = {1, {runmask}, {runmask}};
        if (ThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET_INHERIT, &rm) == -1) {
            fprintf(stderr, "warp-run: runmask 0x%x: %s\n", runmask, strerror(errno));
            return 1;
        }
    }
    struct sched_param sp;
    memset(&sp, 0, sizeof sp);
    sp.sched_priority = prio;
    int e = pthread_setschedparam(pthread_self(), SCHED_RR, &sp);
    if (e != 0) {
        fprintf(stderr, "warp-run: priority %d: %s\n", prio, strerror(e));
        return 1;
    }
    if (one_thread) {
        struct rlimit rl = {1, 1};
        if (setrlimit(RLIMIT_NTHR, &rl) != 0) {
            fprintf(stderr, "warp-run: thread limit 1: %s\n", strerror(errno));
            return 1;
        }
    }
    if (events) {
        int fd = open(WARP_PATH, O_WRONLY);
        if (fd < 0) {
            fprintf(stderr, "WARP LOST: cannot open %s for events: %s\n", WARP_PATH, strerror(errno));
            return WARP_LOST_EXIT;
        }
        if (dup2(fd, STDOUT_FILENO) < 0) return 1;
        if (fd != STDOUT_FILENO) close(fd);
    }
    if (setenv("LD_PRELOAD", lib, 1) != 0) return 1;
    if (member != NULL && setenv("WARP_MEMBER", member, 1) != 0) return 1;
    if (drop && drop_abilities(one_thread) != 0) return 1;
    execv(argv[i], &argv[i]);
    fprintf(stderr, "warp-run: exec %s: %s\n", argv[i], strerror(errno));
    return 127;
}
