/* warpctl: ask warpd, from outside the aged group, which ventd build the aged
 * copy's next start runs. This is the bench's F key.
 *
 *   warpctl swap-fixed    the next start runs ventd-fixed (both planted
 *                         defects compiled out)
 *   warpctl swap-faulty   the next start runs the faulty build again
 *
 * warpctl opens /dev/warp and sends one devctl (DCMD_WARP_SWAP). It never
 * says hello, so it never becomes a member and never parks. warpd refuses the
 * request from a member of the aged group and from any caller that is not
 * root, and it never touches the running member: it records the choice in its
 * --next-build file, and the bench's start script reads that file when it
 * launches the next aged run, whose one process warpd admits (--admit-only).
 *
 * Exit status: 0 recorded, 1 refused (the reason is printed), 2 usage,
 * 86 no /dev/warp (no aged run is open, so nothing can record the choice).
 *
 * Development and test tool, prototype, not for real-world use.
 */
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include "../include/warp_proto.h"

#define DAY_NS ((uint64_t)86400 * 1000000000u)

static int usage(void)
{
    fprintf(stderr, "usage: warpctl swap-fixed|swap-faulty\n");
    return 2;
}

int main(int argc, char **argv)
{
    if (argc != 2) return usage();
    const char *build;
    if (strcmp(argv[1], "swap-fixed") == 0) build = "fixed";
    else if (strcmp(argv[1], "swap-faulty") == 0) build = "faulty";
    else return usage();

    int fd = open(WARP_PATH, O_RDWR | O_CLOEXEC);
    if (fd < 0) {
        fprintf(stderr, "warpctl: cannot open %s: %s (no aged run is open)\n", WARP_PATH, strerror(errno));
        return WARP_LOST_EXIT;
    }
    union warp_msg m;
    memset(&m, 0, sizeof m);
    memcpy(m.swap.build, build, strlen(build));
    int r = devctl(fd, DCMD_WARP_SWAP, &m, sizeof m, NULL);
    close(fd);
    if (r != EOK) {
        fprintf(stderr, "warpctl: warpd refused the swap to the %s build: %s\n", build, strerror(r));
        return 1;
    }
    /* The day rounded to six decimals, as warpd's slog2 lines and the panel show it. */
    const uint64_t unit = DAY_NS / 1000000u;
    uint64_t e = m.swap.now_ns, micro_days = e / unit + ((e % unit) * 2 >= unit ? 1 : 0);
    printf("warpctl: warpd recorded it at virtual day %" PRIu64 ".%06" PRIu64
           ": the aged copy's next start runs the %s build\n",
           micro_days / 1000000u, micro_days % 1000000u, build);
    return 0;
}
