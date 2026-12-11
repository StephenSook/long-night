/* warp-run: start one member of the aged group.
 *
 * Pins the program to the aged CPU with a runmask that its threads and
 * children inherit, gives it an explicit priority, preloads libwarp.so and
 * (with --events) points its standard output at /dev/warp so each line it
 * prints becomes an event stamped with the virtual instant. Then it execs the
 * program unchanged.
 *
 * Usage: warp-run --lib PATH [--member N] [--runmask HEX] [--prio N] [--events] -- program [args...]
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
#include <sys/neutrino.h>
#include <unistd.h>

#include "../include/warp_proto.h"

static void usage(void)
{
    fprintf(stderr, "usage: warp-run --lib PATH [--member N] [--runmask HEX] [--prio N] [--events] -- program [args...]\n");
    exit(2);
}

int main(int argc, char **argv)
{
    const char *lib = NULL, *member = NULL;
    unsigned runmask = 0x8; /* CPU 3 (probe P7) */
    int prio = 10, events = 0, i = 1;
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
    execv(argv[i], &argv[i]);
    fprintf(stderr, "warp-run: exec %s: %s\n", argv[i], strerror(errno));
    return 127;
}
