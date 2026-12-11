/* PLANTED: a park on warpd sent with a real kernel timeout.
 *
 * The member arms TimerTimeout for the SEND and REPLY states (2 s of real
 * time) and then sends a park for virtual hour 1 on its own /dev/warp
 * connection. The thread sits REPLY-blocked on warpd like any parked thread,
 * but the kernel will end the wait on real time, so warpd must read the
 * armed timeout before it counts the thread as parked: the run must be VOID
 * with an uncovered REPLY wait. Run by tests/guest/planted_fixes.py. Test
 * fixture only.
 */
#include <devctl.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/neutrino.h>
#include <time.h>
#include <unistd.h>

#include "../../engine/include/warp_proto.h"

int main(void)
{
    int fd = open(WARP_PATH, O_RDWR);
    if (fd < 0) return 1;
    union warp_msg m;
    memset(&m, 0, sizeof m);
    m.park.deadline_ns = 3600ULL * 1000000000ULL;
    uint64_t real = 2000000000ULL;
    if (TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY, NULL, &real, NULL) == -1) return 1;
    int r = devctl(fd, DCMD_WARP_PARK, &m, sizeof m, NULL);
    printf("read {\"rc\":%d}\n", r);
    return fflush(stdout) == 0 ? 0 : 1;
}
