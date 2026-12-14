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
#include <stdatomic.h>
#include <stddef.h>
#include <string.h>
#include <sys/neutrino.h>

#include "warp_internal.h"

#define MAX_TIMERS 1024 /* live at one time in one process */

/* Storage for the live timers. A slot is used again once its timer is deleted.
 * An id never is: warpd releases equal deadlines in id order, which is creation
 * order, and a request that still names a deleted timer must be refused. Atomics
 * and no lock, because QNX allows timer_delete in a signal handler. */
enum { SLOT_FREE = 0, SLOT_TAKEN = -1 }; /* any other value of id is the live timer's */
static struct slot {
    _Atomic int id;
    _Atomic clockid_t clock;
    struct sigevent registered; /* what MsgRegisterEvent gave back, SIGEV_NONE if nothing */
} slots[MAX_TIMERS];
static _Atomic int last_id = WARP_TIMER_ID_BASE - 1;

static int is_warp(timer_t id) { return id >= WARP_TIMER_ID_BASE; }

/* Each wrapper looks libc's version up on first use. Its pointer is atomic:
 * two threads may make that first call together, and both find the same one. */
static void *next(const char *name)
{
    void *p = dlsym(RTLD_NEXT, name);
    if (p == NULL) warp_lost("dlsym(RTLD_NEXT) failed for a forwarded timer call", ENOSYS);
    return p;
}

static int call(int dcmd, union warp_msg *m)
{
    int r;
    do { /* EINTR: a signal came before warpd took the request, so it can go again */
        r = devctl(warp_fd(), dcmd, m, sizeof *m, NULL);
    } while (r == EINTR);
    if (r == EOK) return 0;
    if (r == EINVAL || r == EEXIST || r == EAGAIN) return r;
    warp_lost("timer request to " WARP_PATH " failed", r);
}

/* Saturates, as warp_deadline does: past 64 bits of nanoseconds is "never". */
static uint64_t ts_ns(const struct timespec *ts)
{
    unsigned __int128 v = (unsigned __int128)(uint64_t)ts->tv_sec * NS_PER_S + (uint64_t)ts->tv_nsec;
    return v > UINT64_MAX ? UINT64_MAX : (uint64_t)v;
}

static int bad_ts(const struct timespec *ts)
{
    return ts->tv_sec < 0 || ts->tv_nsec < 0 || ts->tv_nsec >= (long)NS_PER_S;
}

/* A free slot, now taken, or NULL when all are in use. */
static struct slot *take_slot(void)
{
    for (int i = 0; i < MAX_TIMERS; i++) {
        int was = SLOT_FREE;
        if (atomic_compare_exchange_strong(&slots[i].id, &was, SLOT_TAKEN)) {
            SIGEV_NONE_INIT(&slots[i].registered);
            return &slots[i];
        }
    }
    return NULL;
}

/* The live timer's slot, or NULL if the id names no live timer. */
static struct slot *find_slot(timer_t id)
{
    for (int i = 0; i < MAX_TIMERS; i++)
        if (atomic_load(&slots[i].id) == id) return &slots[i];
    return NULL;
}

/* Gives a slot back once warpd holds no timer for it. The registration goes
 * too: the kernel refuses new ones (EAGAIN) long before the slots run out.
 * Keeps errno. */
static void free_slot(struct slot *s)
{
    int saved = errno;
    if (SIGEV_GET_TYPE(&s->registered) != SIGEV_NONE) MsgUnregisterEvent(&s->registered);
    atomic_store(&s->id, SLOT_FREE);
    errno = saved;
}

/* A forked child has none of its parent's timers. Their event registrations
 * belong to the parent, so they are left alone. */
void warp_timers_after_fork(void)
{
    for (int i = 0; i < MAX_TIMERS; i++) {
        SIGEV_NONE_INIT(&slots[i].registered);
        atomic_store(&slots[i].id, SLOT_FREE);
    }
}

/* The next id, or -1 once every one has been given out. */
static int new_id(void)
{
    int last = atomic_load(&last_id);
    do {
        if (last == INT32_MAX) return -1;
    } while (!atomic_compare_exchange_weak(&last_id, &last, last + 1));
    return last + 1;
}

#ifndef WARP_OMIT_timer_create
WARP_API int timer_create(clockid_t clock, struct sigevent *evp, timer_t *timerid)
{
    if (!warp_virtual_clock(clock)) {
        static int (*_Atomic real)(clockid_t, struct sigevent *, timer_t *);
        if (real == NULL) real = (int (*)(clockid_t, struct sigevent *, timer_t *))next("timer_create");
        return real(clock, evp, timerid);
    }
    if (timerid == NULL) {
        errno = EFAULT;
        return -1;
    }
    if (evp != NULL && SIGEV_GET_TYPE(evp) == SIGEV_THREAD) {
        errno = ENOTSUP;
        return -1;
    }
    struct slot *s = take_slot();
    timer_t id = s != NULL ? new_id() : -1;
    if (id == -1) {
        if (s != NULL) free_slot(s);
        errno = EAGAIN;
        return -1;
    }

    union warp_msg m;
    memset(&m, 0, sizeof m);
    m.timer.id = id;
    if (evp == NULL) SIGEV_SIGNAL_VALUE_INT_INIT(&m.timer.event, SIGALRM, id); /* POSIX default */
    else m.timer.event = *evp;
    int type = SIGEV_GET_TYPE(&m.timer.event);
    if (type == SIGEV_SIGNAL || type == SIGEV_SIGNAL_CODE || type == SIGEV_SIGNAL_THREAD)
        m.timer.signo = m.timer.event.sigev_signo;
    if (type == SIGEV_SIGNAL_THREAD) m.timer.flags = WARP_TIMER_TO_THREAD;
#ifndef WARP_PLANTED_NO_REGISTER /* planted build only (libwarp/Makefile): the registration left out */
    if (SIGEV_GET_TYPE(&m.timer.event) != SIGEV_NONE) {
        if (MsgRegisterEvent(&m.timer.event, warp_fd()) == -1) {
            free_slot(s);
            return -1; /* errno from MsgRegisterEvent */
        }
        s->registered = m.timer.event;
    }
#endif
    atomic_store(&s->clock, clock);
    int r = call(DCMD_WARP_TIMER_NEW, &m);
    if (r != 0) {
        free_slot(s);
        errno = r;
        return -1;
    }
    atomic_store(&s->id, id);
    *timerid = id;
    return 0;
}
#endif

#ifndef WARP_OMIT_timer_settime
WARP_API int timer_settime(timer_t id, int flags, const struct itimerspec *value, struct itimerspec *ovalue)
{
    if (!is_warp(id)) {
        static int (*_Atomic real)(timer_t, int, const struct itimerspec *, struct itimerspec *);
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
    struct slot *s = find_slot(id);
    if (s == NULL) {
        errno = EINVAL;
        return -1;
    }
    union warp_msg m;
    memset(&m, 0, sizeof m);
    m.timer.id = id;
    m.timer.interval_ns = ts_ns(&value->it_interval);
    if (ts_ns(&value->it_value) != 0) {
        uint64_t expiry;
        int r = warp_deadline(atomic_load(&s->clock), (flags & TIMER_ABSTIME) != 0, &value->it_value, &expiry);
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
        static int (*_Atomic real)(timer_t, struct itimerspec *);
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

/* warpd counts an overrun when a timer expires while the signal it raised last
 * is still pending. As on the kernel (tests/guest/timer_compare.c), reading the
 * count sets it to 0, arming the timer does not, and a pulse timer (pulses
 * queue) has none. One difference: once a program has taken a signal that was
 * already pending with sigwait, the QNX 8.0 kernel can count the next
 * expirations as overruns and raise nothing. Here the next one raises its signal.
 * Where another source raises the same signal, see signal_due in engine/warpd. */
#ifndef WARP_OMIT_timer_getoverrun
WARP_API int timer_getoverrun(timer_t id)
{
    if (!is_warp(id)) {
        static int (*_Atomic real)(timer_t);
        if (real == NULL) real = (int (*)(timer_t))next("timer_getoverrun");
        return real(id);
    }
    union warp_msg m;
    memset(&m, 0, sizeof m);
    m.timer.id = id;
    m.timer.flags = WARP_TIMER_TAKE_OVERRUN;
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
        static int (*_Atomic real)(timer_t);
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
    struct slot *s = find_slot(id); /* only one caller can have deleted it */
    if (s != NULL) free_slot(s);
    return 0;
}
#endif
