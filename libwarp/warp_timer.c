/* warp_timer.c: POSIX timers on virtual clocks. timer_create registers the
 * caller's notification with MsgRegisterEvent on the /dev/warp connection and
 * warpd keeps the timer; at its virtual expiry warpd delivers the event with
 * MsgDeliverEvent. Timers on CPU-time clocks are forwarded to libc unchanged.
 * SIGEV_THREAD notification is not supported (ENOTSUP).
 *
 * Each wrapper can be left out of a mutant build with -DWARP_OMIT_<name>.
 *
 * Development and test tool, prototype, not for real-world use.
 */
#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <stddef.h>
#include <string.h>
#include <sys/neutrino.h>

#include "warp_internal.h"

#define MAX_TIMERS 1024

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static int next_index;
static clockid_t clock_of[MAX_TIMERS];

static int is_warp(timer_t id) { return id >= WARP_TIMER_ID_BASE && id < WARP_TIMER_ID_BASE + MAX_TIMERS; }

static void *next(const char *name)
{
    void *p = dlsym(RTLD_NEXT, name);
    if (p == NULL) warp_lost("dlsym(RTLD_NEXT) failed for a forwarded timer call", ENOSYS);
    return p;
}

static int call(int dcmd, union warp_msg *m)
{
    int r = devctl(warp_fd(), dcmd, m, sizeof *m, NULL);
    if (r == EOK) return 0;
    if (r == EINVAL || r == EEXIST || r == EAGAIN) return r;
    warp_lost("timer request to " WARP_PATH " failed", r);
}

static uint64_t ts_ns(const struct timespec *ts)
{
    return (uint64_t)ts->tv_sec * NS_PER_S + (uint64_t)ts->tv_nsec;
}

static int bad_ts(const struct timespec *ts)
{
    return ts->tv_sec < 0 || ts->tv_nsec < 0 || ts->tv_nsec >= (long)NS_PER_S;
}

#ifndef WARP_OMIT_timer_create
WARP_API int timer_create(clockid_t clock, struct sigevent *evp, timer_t *timerid)
{
    if (!warp_virtual_clock(clock)) {
        static int (*real)(clockid_t, struct sigevent *, timer_t *);
        if (real == NULL) real = (int (*)(clockid_t, struct sigevent *, timer_t *))next("timer_create");
        return real(clock, evp, timerid);
    }
    if (timerid == NULL) {
        errno = EFAULT;
        return -1;
    }
    pthread_mutex_lock(&lock);
    if (next_index >= MAX_TIMERS) {
        pthread_mutex_unlock(&lock);
        errno = EAGAIN;
        return -1;
    }
    int index = next_index++;
    pthread_mutex_unlock(&lock);
    timer_t id = WARP_TIMER_ID_BASE + index;

    union warp_msg m;
    memset(&m, 0, sizeof m);
    m.timer.id = id;
    if (evp == NULL) {
        SIGEV_SIGNAL_VALUE_INT_INIT(&m.timer.event, SIGALRM, id); /* POSIX default */
    } else {
        int type = SIGEV_GET_TYPE(evp);
        if (type == SIGEV_THREAD) {
            errno = ENOTSUP;
            return -1;
        }
        m.timer.event = *evp;
    }
#ifndef WARP_PLANTED_NO_REGISTER /* planted build only (libwarp/Makefile): the registration left out */
    if (SIGEV_GET_TYPE(&m.timer.event) != SIGEV_NONE && MsgRegisterEvent(&m.timer.event, warp_fd()) == -1)
        return -1; /* errno from MsgRegisterEvent */
#endif
    clock_of[index] = clock;
    int r = call(DCMD_WARP_TIMER_NEW, &m);
    if (r != 0) {
        errno = r;
        return -1;
    }
    *timerid = id;
    return 0;
}
#endif

#ifndef WARP_OMIT_timer_settime
WARP_API int timer_settime(timer_t id, int flags, const struct itimerspec *value, struct itimerspec *ovalue)
{
    if (!is_warp(id)) {
        static int (*real)(timer_t, int, const struct itimerspec *, struct itimerspec *);
        if (real == NULL) real = (int (*)(timer_t, int, const struct itimerspec *, struct itimerspec *))next("timer_settime");
        return real(id, flags, value, ovalue);
    }
    if (value == NULL) {
        errno = EFAULT;
        return -1;
    }
    if (bad_ts(&value->it_value) || bad_ts(&value->it_interval)) {
        errno = EINVAL;
        return -1;
    }
    union warp_msg m;
    memset(&m, 0, sizeof m);
    m.timer.id = id;
    m.timer.interval_ns = ts_ns(&value->it_interval);
    if (ts_ns(&value->it_value) != 0) {
        uint64_t expiry;
        int r = warp_deadline(clock_of[id - WARP_TIMER_ID_BASE], (flags & TIMER_ABSTIME) != 0, &value->it_value, &expiry);
        if (r != 0) {
            errno = r;
            return -1;
        }
        m.timer.value_ns = expiry != 0 ? expiry : 1; /* 0 means disarm on the wire */
    }
    int r = call(DCMD_WARP_TIMER_SET, &m);
    if (r != 0) {
        errno = r;
        return -1;
    }
    if (ovalue != NULL) {
        ovalue->it_value = warp_ts(m.timer.old_value_ns);
        ovalue->it_interval = warp_ts(m.timer.old_interval_ns);
    }
    return 0;
}
#endif

#ifndef WARP_OMIT_timer_gettime
WARP_API int timer_gettime(timer_t id, struct itimerspec *value)
{
    if (!is_warp(id)) {
        static int (*real)(timer_t, struct itimerspec *);
        if (real == NULL) real = (int (*)(timer_t, struct itimerspec *))next("timer_gettime");
        return real(id, value);
    }
    if (value == NULL) {
        errno = EFAULT;
        return -1;
    }
    union warp_msg m;
    memset(&m, 0, sizeof m);
    m.timer.id = id;
    int r = call(DCMD_WARP_TIMER_GET, &m);
    if (r != 0) {
        errno = r;
        return -1;
    }
    value->it_value = warp_ts(m.timer.value_ns);
    value->it_interval = warp_ts(m.timer.interval_ns);
    return 0;
}
#endif

#ifndef WARP_OMIT_timer_getoverrun
WARP_API int timer_getoverrun(timer_t id)
{
    if (!is_warp(id)) {
        static int (*real)(timer_t);
        if (real == NULL) real = (int (*)(timer_t))next("timer_getoverrun");
        return real(id);
    }
    union warp_msg m;
    memset(&m, 0, sizeof m);
    m.timer.id = id;
    int r = call(DCMD_WARP_TIMER_GET, &m);
    if (r != 0) {
        errno = r;
        return -1;
    }
    return (int)m.timer.overrun;
}
#endif

#ifndef WARP_OMIT_timer_delete
WARP_API int timer_delete(timer_t id)
{
    if (!is_warp(id)) {
        static int (*real)(timer_t);
        if (real == NULL) real = (int (*)(timer_t))next("timer_delete");
        return real(id);
    }
    union warp_msg m;
    memset(&m, 0, sizeof m);
    m.timer.id = id;
    int r = call(DCMD_WARP_TIMER_DEL, &m);
    if (r != 0) {
        errno = r;
        return -1;
    }
    return 0;
}
#endif
