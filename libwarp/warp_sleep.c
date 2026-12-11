/* warp_sleep.c: sleeps. clock_nanosleep, nanosleep, sleep, usleep and delay each
 * replace the libc call completely: they park on /dev/warp and never call the
 * libc version, so the TimerTimeout that libc would use underneath is never
 * reached and nothing is counted twice (probe P3).
 *
 * Each wrapper can be left out of a mutant build with -DWARP_OMIT_<name>.
 *
 * Development and test tool, prototype, not for real-world use.
 */
#include <errno.h>
#include <stddef.h>
#include <unistd.h>

#include "warp_internal.h"

/* Park until deadline; on a signal, report the time left. */
static int sleep_until(uint64_t deadline, uint64_t *left)
{
    int r = warp_park(deadline);
    if (left != NULL) {
        uint64_t now = warp_elapsed();
        *left = r == EINTR && deadline > now ? deadline - now : 0;
    }
    return r;
}

#ifndef WARP_OMIT_clock_nanosleep
WARP_API int clock_nanosleep(clockid_t id, int flags, const struct timespec *rqtp, struct timespec *rmtp)
{
    if (!warp_virtual_clock(id)) return EINVAL; /* CPU-time clocks cannot be slept on */
    if (rqtp == NULL) return EFAULT;
    int absolute = (flags & TIMER_ABSTIME) != 0;
    uint64_t deadline, left = 0;
    int r = warp_deadline(id, absolute, rqtp, &deadline);
    if (r != 0) return r;
    r = sleep_until(deadline, &left);
    if (r == EINTR && !absolute && rmtp != NULL) *rmtp = warp_ts(left);
    return r;
}
#endif

#ifndef WARP_OMIT_nanosleep
WARP_API int nanosleep(const struct timespec *rqtp, struct timespec *rmtp)
{
    if (rqtp == NULL) {
        errno = EFAULT;
        return -1;
    }
    uint64_t deadline, left = 0;
    int r = warp_deadline(CLOCK_MONOTONIC, 0, rqtp, &deadline);
    if (r == 0) r = sleep_until(deadline, &left);
    if (r == 0) return 0;
    if (r == EINTR && rmtp != NULL) *rmtp = warp_ts(left);
    errno = r;
    return -1;
}
#endif

#ifndef WARP_OMIT_sleep
WARP_API unsigned sleep(unsigned seconds)
{
    uint64_t left = 0;
    if (sleep_until(warp_elapsed() + (uint64_t)seconds * NS_PER_S, &left) == 0) return 0;
    return (unsigned)((left + NS_PER_S - 1) / NS_PER_S);
}
#endif

#ifndef WARP_OMIT_usleep
WARP_API int usleep(useconds_t usec)
{
    if (sleep_until(warp_elapsed() + (uint64_t)usec * 1000u, NULL) == 0) return 0;
    errno = EINTR;
    return -1;
}
#endif

#ifndef WARP_OMIT_delay
/* QNX's delay(): sleep for ms milliseconds; on a signal, return the whole
 * milliseconds left, as libc's does (time left / 1,000,000, rounded down). */
WARP_API unsigned delay(unsigned ms)
{
    uint64_t left = 0;
    if (sleep_until(warp_elapsed() + (uint64_t)ms * 1000000u, &left) == 0) return 0;
    return (unsigned)(left / 1000000u);
}
#endif
