/* warp_tt.c: TimerTimeout() and TimerTimeout_r().
 *
 * Two forms run on virtual time:
 * - the sleep form (_NTO_TIMEOUT_NANOSLEEP, how libc's sleep() and delay()
 *   sleep): the thread parks on /dev/warp until the virtual deadline, and
 *   *otime gets the time left (0 unless a signal ended the sleep early);
 * - a timeout for the next kernel call whose deadline has already passed on
 *   the virtual clock (a zero relative timeout included): it is passed to the
 *   kernel as an immediate timeout (ntime NULL), so that call times out at
 *   once if it would block.
 * A timeout for the next kernel call that is still in the future is passed to
 * the kernel unchanged: that wait runs on real time, warpd sees the armed
 * kernel timeout, logs it as uncovered and voids the run (coverage register,
 * UNCOVERED row). Making it virtual would need the next kernel call itself.
 * CPU-time clocks, TIMER_TOLERANCE and a NULL ntime go to the kernel as they
 * are.
 *
 * Each wrapper can be left out of a mutant build with -DWARP_OMIT_<name>.
 *
 * Development and test tool, prototype, not for real-world use.
 */
#include <dlfcn.h>
#include <errno.h>
#include <stddef.h>
#include <sys/neutrino.h>
#include <time.h>

#include "warp_internal.h"

typedef int (*tt_fn)(clockid_t, _Uint32t, const struct sigevent *, const _Uint64t *, _Uint64t *);

static tt_fn real_tt;

/* Resolved at load time, before the program runs: dlsym can allocate, and
 * libc's mutex code calls TimerTimeout_r, so resolving on first use could
 * re-enter this file before real_tt is set. */
__attribute__((constructor)) static void tt_init(void)
{
    real_tt = (tt_fn)dlsym(RTLD_NEXT, "TimerTimeout_r");
    if (real_tt == NULL) warp_lost("dlsym(RTLD_NEXT) failed for TimerTimeout_r", ENOSYS);
}

/* TimerTimeout_r semantics: 0 or a non-negative result, or -errno. */
static int tt_core(clockid_t id, _Uint32t flags, const struct sigevent *notify, const _Uint64t *ntime,
                   _Uint64t *otime)
{
    if (!warp_virtual_clock(id) || (flags & TIMER_TOLERANCE) != 0 || ntime == NULL ||
        (notify != NULL && SIGEV_GET_TYPE(notify) != SIGEV_UNBLOCK))
        return real_tt(id, flags, notify, ntime, otime); /* the kernel judges these as it always does */
    uint64_t deadline;
    if ((flags & TIMER_ABSTIME) != 0) {
        uint64_t base = warp_clock_base(id);
        deadline = *ntime > base ? *ntime - base : 0;
    } else {
        uint64_t now = warp_elapsed();
        if (*ntime > UINT64_MAX - warp_clock_base(id) - now) return -EOVERFLOW;
        deadline = now + *ntime;
    }
    if ((flags & _NTO_TIMEOUT_NANOSLEEP) != 0) {
        int r = warp_park(deadline);
        if (otime != NULL) {
            uint64_t now = warp_elapsed();
            *otime = r == EINTR && deadline > now ? deadline - now : 0;
        }
        return r == EINTR ? -EINTR : 0;
    }
    if (deadline <= warp_elapsed())
        return real_tt(id, flags & _NTO_TIMEOUT_MASK, NULL, NULL, otime); /* immediate */
    return real_tt(id, flags, notify, ntime, otime); /* future: real kernel timeout, voids the run */
}

#ifndef WARP_OMIT_TimerTimeout
WARP_API int TimerTimeout(clockid_t id, _Uint32t flags, const struct sigevent *notify, const _Uint64t *ntime,
                          _Uint64t *otime)
{
    int r = tt_core(id, flags, notify, ntime, otime);
    if (r < 0) {
        errno = -r;
        return -1;
    }
    return r;
}
#endif

#ifndef WARP_OMIT_TimerTimeout_r
WARP_API int TimerTimeout_r(clockid_t id, _Uint32t flags, const struct sigevent *notify, const _Uint64t *ntime,
                            _Uint64t *otime)
{
    return tt_core(id, flags, notify, ntime, otime);
}
#endif
