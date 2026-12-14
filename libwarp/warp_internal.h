/* warp_internal.h: shared internals of libwarp.so. Nothing here is exported:
 * the library is built with -fvisibility=hidden and only the wrappers carry
 * WARP_API. Wrappers call these helpers directly, never each other through the
 * dynamic symbol table, so one program call is handled exactly once.
 *
 * Development and test tool, prototype, not for real-world use.
 */
#ifndef WARP_INTERNAL_H
#define WARP_INTERNAL_H

#include <stdint.h>
#include <time.h>

#include "../engine/include/warp_proto.h"

#define WARP_API __attribute__((visibility("default")))
#define NS_PER_S 1000000000ULL

/* 1 if the clock is one libwarp makes virtual. */
int warp_virtual_clock(clockid_t id);

/* Current virtual elapsed time (ns since the run started). Exits with
 * WARP_LOST_EXIT if warpd has shut down. */
uint64_t warp_elapsed(void);

/* Base that turns elapsed time into a reading of a virtual clock. */
uint64_t warp_clock_base(clockid_t id);

/* Block until virtual elapsed time reaches deadline. Returns 0, or EINTR if a
 * signal unblocked the wait first. Any other failure exits with WARP_LOST_EXIT. */
int warp_park(uint64_t deadline);

/* Forget the parent's timers in a forked child. */
void warp_timers_after_fork(void);

/* Connection to /dev/warp, for devctl and MsgRegisterEvent. */
int warp_fd(void);

/* Report that warpd is gone and exit. libwarp never falls back to real time. */
void warp_lost(const char *why, int err) __attribute__((noreturn));

/* Absolute elapsed deadline for a timespec on a virtual clock. Relative
 * values are added to now; absolute values before the run started map to 0.
 * Saturates instead of overflowing. Returns EINVAL for a malformed timespec. */
int warp_deadline(clockid_t id, int absolute, const struct timespec *ts, uint64_t *out);

static inline struct timespec warp_ts(uint64_t ns)
{
    struct timespec ts;
    ts.tv_sec = (time_t)(ns / NS_PER_S);
    ts.tv_nsec = (long)(ns % NS_PER_S);
    return ts;
}

#endif
