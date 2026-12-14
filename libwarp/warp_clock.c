/* warp_clock.c: clock reads. clock_gettime, time, gettimeofday, ClockTime and
 * ClockTime_r return virtual time for CLOCK_REALTIME, CLOCK_MONOTONIC and
 * CLOCK_SOFTTIME. CPU-time clocks stay real (they measure work done, not the
 * passage of time) and are forwarded to libc. Setting a clock is refused.
 *
 * Each wrapper can be left out of a mutant build with -DWARP_OMIT_<name>.
 *
 * Development and test tool, prototype, not for real-world use.
 */
#include <dlfcn.h>
#include <errno.h>
#include <stddef.h>
#include <sys/neutrino.h>
#include <sys/time.h>

#include "warp_internal.h"

static uint64_t virtual_now(clockid_t id) { return warp_clock_base(id) + warp_elapsed(); }

#ifndef WARP_OMIT_clock_gettime
WARP_API int clock_gettime(clockid_t id, struct timespec *tp)
{
    if (!warp_virtual_clock(id)) {
        static int (*_Atomic real)(clockid_t, struct timespec *);
        if (real == NULL) real = (int (*)(clockid_t, struct timespec *))dlsym(RTLD_NEXT, "clock_gettime");
        if (real == NULL) {
            errno = ENOSYS;
            return -1;
        }
        return real(id, tp);
    }
    if (tp == NULL) {
        errno = EFAULT;
        return -1;
    }
    *tp = warp_ts(virtual_now(id));
    return 0;
}
#endif

#ifndef WARP_OMIT_time
WARP_API time_t time(time_t *out)
{
    time_t t = (time_t)(virtual_now(CLOCK_REALTIME) / NS_PER_S);
    if (out != NULL) *out = t;
    return t;
}
#endif

#ifndef WARP_OMIT_gettimeofday
WARP_API int gettimeofday(struct timeval *tv, void *tz)
{
    (void)tz; /* obsolete; QNX keeps the zone in TZ */
    if (tv != NULL) {
        uint64_t ns = virtual_now(CLOCK_REALTIME);
        tv->tv_sec = (time_t)(ns / NS_PER_S);
        tv->tv_usec = (suseconds_t)((ns % NS_PER_S) / 1000);
    }
    return 0;
}
#endif

/* ClockTime returns -1 and sets errno; ClockTime_r returns the negative error. */
static int clock_time(clockid_t id, const _Uint64t *new_ns, _Uint64t *old_ns, int (*real)(clockid_t, const _Uint64t *, _Uint64t *))
{
    if (!warp_virtual_clock(id)) {
        if (real == NULL) return -ENOSYS;
        int r = real(id, new_ns, old_ns);
        return r;
    }
    if (new_ns != NULL) return -EPERM; /* a member may not move the virtual clock */
    if (old_ns != NULL) *old_ns = virtual_now(id);
    return 0;
}

#ifndef WARP_OMIT_ClockTime
WARP_API int ClockTime(clockid_t id, const _Uint64t *new_ns, _Uint64t *old_ns)
{
    if (!warp_virtual_clock(id)) {
        static int (*_Atomic real)(clockid_t, const _Uint64t *, _Uint64t *);
        if (real == NULL) real = (int (*)(clockid_t, const _Uint64t *, _Uint64t *))dlsym(RTLD_NEXT, "ClockTime");
        if (real == NULL) {
            errno = ENOSYS;
            return -1;
        }
        return real(id, new_ns, old_ns); /* already -1 and errno on failure */
    }
    int r = clock_time(id, new_ns, old_ns, NULL);
    if (r < 0) {
        errno = -r;
        return -1;
    }
    return 0;
}
#endif

#ifndef WARP_OMIT_ClockTime_r
WARP_API int ClockTime_r(clockid_t id, const _Uint64t *new_ns, _Uint64t *old_ns)
{
    static int (*_Atomic real)(clockid_t, const _Uint64t *, _Uint64t *);
    if (!warp_virtual_clock(id) && real == NULL)
        real = (int (*)(clockid_t, const _Uint64t *, _Uint64t *))dlsym(RTLD_NEXT, "ClockTime_r");
    return clock_time(id, new_ns, old_ns, real);
}
#endif
