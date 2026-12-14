/* warp_wait.c: timed waits on virtual time.
 *
 * Semaphores (sem_timedwait, sem_clockwait, sem_timedwait_np,
 * sem_timedwait_monotonic), message queues (mq_timedreceive, mq_clockreceive,
 * mq_timedreceive_monotonic, mq_timedsend, mq_clocksend,
 * mq_timedsend_monotonic), poll, ppoll, select, pselect and condition
 * variables (pthread_cond_timedwait, pthread_cond_clockwait).
 *
 * Each wrapper replaces the libc call completely (libc's versions arm a real
 * kernel timeout through TimerTimeout, probe P3): it tries the call once
 * without blocking; if that would block, the thread parks on /dev/warp until
 * the virtual deadline, then tries once more. So the thread waits parked on
 * warpd, never in a kernel wait with a real timeout, and warpd releases it at
 * the exact virtual deadline.
 *
 * Limit: exact for single-thread members, the counted shape, where nothing in
 * the group can make the object ready while its only thread is parked. If
 * another process makes it ready during the park, the waiter sees that at the
 * deadline, not at once. A signal during the park ends the wait with EINTR;
 * condition-variable waits then return 0, as libc's do. An untimed wait (no
 * timeout, or a negative poll timeout) and a zero timeout go to libc
 * unchanged. A clock libwarp does not make virtual goes to libc unchanged.
 *
 * Each wrapper can be left out of a mutant build with -DWARP_OMIT_<name>.
 *
 * Development and test tool, prototype, not for real-world use.
 */
#include <dlfcn.h>
#include <errno.h>
#include <mqueue.h>
#include <poll.h>
#include <pthread.h>
#include <semaphore.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/select.h>
#include <sys/time.h>

#include "warp_internal.h"

#define WOULD_BLOCK (-1) /* a try's result: the call would have blocked */

static void *next(const char *name)
{
    void *p = dlsym(RTLD_NEXT, name);
    if (p == NULL) warp_lost("dlsym(RTLD_NEXT) failed for a timed wait", ENOSYS);
    return p;
}

/* real_<name>: libc's own <name>, typed from its declaration in the header.
 * Atomic: two threads may make their first call together. */
#define REAL(name) \
    static __typeof__(name) *_Atomic real_##name; \
    if (real_##name == NULL) real_##name = (__typeof__(name) *)next(#name)

/* One try that cannot block: 0 done, WOULD_BLOCK, or an errno. */
typedef int (*try_fn)(void *arg);

/* The common shape: try; if it would block, check the timeout, park until
 * the deadline, try once more. Returns 0, an errno, ETIMEDOUT or EINTR. */
static int timed(clockid_t clock, int absolute, const struct timespec *ts, try_fn attempt, void *arg)
{
    int r = attempt(arg);
    if (r != WOULD_BLOCK) return r;
    uint64_t deadline;
    r = warp_deadline(clock, absolute, ts, &deadline); /* checked only when the call would block (POSIX) */
    if (r != 0) return r;
    if (deadline > warp_elapsed() && warp_park(deadline) == EINTR) return EINTR;
    r = attempt(arg);
    return r == WOULD_BLOCK ? ETIMEDOUT : r;
}

static int fail(int e)
{
    errno = e;
    return -1;
}

static const struct timespec zero_ts = {0, 0};

/* --- semaphores ----------------------------------------------------------- */

static int sem_try(void *arg)
{
    if (sem_trywait((sem_t *)arg) == 0) return 0;
    return errno == EAGAIN ? WOULD_BLOCK : errno;
}

static int sem_wait_until(sem_t *sem, clockid_t clock, const struct timespec *abs)
{
    int r = timed(clock, 1, abs, sem_try, sem);
    return r == 0 ? 0 : fail(r);
}

#ifndef WARP_OMIT_sem_timedwait
WARP_API int sem_timedwait(sem_t *sem, const struct timespec *abs)
{
    REAL(sem_timedwait);
    if (abs == NULL) return real_sem_timedwait(sem, abs);
    return sem_wait_until(sem, CLOCK_REALTIME, abs);
}
#endif

#ifndef WARP_OMIT_sem_timedwait_monotonic
WARP_API int sem_timedwait_monotonic(sem_t *sem, const struct timespec *abs)
{
    REAL(sem_timedwait_monotonic);
    if (abs == NULL) return real_sem_timedwait_monotonic(sem, abs);
    return sem_wait_until(sem, CLOCK_MONOTONIC, abs);
}
#endif

#ifndef WARP_OMIT_sem_clockwait
WARP_API int sem_clockwait(sem_t *const sem, clockid_t clock, const struct timespec *abs)
{
    REAL(sem_clockwait);
    if (abs == NULL || !warp_virtual_clock(clock)) return real_sem_clockwait(sem, clock, abs);
    return sem_wait_until(sem, clock, abs);
}
#endif

#ifndef WARP_OMIT_sem_timedwait_np
WARP_API int sem_timedwait_np(sem_t *const sem, const struct timespec *const abs, clockid_t clock)
{
    REAL(sem_timedwait_np);
    if (abs == NULL || !warp_virtual_clock(clock)) return real_sem_timedwait_np(sem, abs, clock);
    return sem_wait_until(sem, clock, abs);
}
#endif

/* --- message queues -------------------------------------------------------- */

/* A try is libc's own clocked call with a deadline already passed: libc arms
 * that as an immediate timeout, so it returns at once with the message, with
 * room made, or with ETIMEDOUT (would block). A queue opened O_NONBLOCK gives
 * EAGAIN, which is returned as it is. */
struct mq_op {
    mqd_t mq;
    char *rbuf;
    const char *sbuf;
    size_t len;
    unsigned *rprio;
    unsigned sprio;
    ssize_t got;
};

static int mq_recv_try(void *arg)
{
    struct mq_op *op = arg;
    REAL(mq_clockreceive);
    op->got = real_mq_clockreceive(op->mq, op->rbuf, op->len, op->rprio, CLOCK_MONOTONIC, &zero_ts);
    if (op->got >= 0) return 0;
    return errno == ETIMEDOUT ? WOULD_BLOCK : errno;
}

static int mq_send_try(void *arg)
{
    struct mq_op *op = arg;
    REAL(mq_clocksend);
    if (real_mq_clocksend(op->mq, op->sbuf, op->len, op->sprio, CLOCK_MONOTONIC, &zero_ts) == 0) return 0;
    return errno == ETIMEDOUT ? WOULD_BLOCK : errno;
}

static ssize_t mq_recv_until(mqd_t mq, char *buf, size_t len, unsigned *prio, clockid_t clock,
                             const struct timespec *abs)
{
    struct mq_op op = {.mq = mq, .rbuf = buf, .len = len, .rprio = prio, .got = -1};
    int r = timed(clock, 1, abs, mq_recv_try, &op);
    return r == 0 ? op.got : fail(r);
}

static int mq_send_until(mqd_t mq, const char *buf, size_t len, unsigned prio, clockid_t clock,
                         const struct timespec *abs)
{
    struct mq_op op = {.mq = mq, .sbuf = buf, .len = len, .sprio = prio};
    int r = timed(clock, 1, abs, mq_send_try, &op);
    return r == 0 ? 0 : fail(r);
}

#ifndef WARP_OMIT_mq_timedreceive
WARP_API ssize_t mq_timedreceive(mqd_t mq, char *buf, size_t len, unsigned *prio, const struct timespec *abs)
{
    REAL(mq_timedreceive);
    if (abs == NULL) return real_mq_timedreceive(mq, buf, len, prio, abs);
    return mq_recv_until(mq, buf, len, prio, CLOCK_REALTIME, abs);
}
#endif

#ifndef WARP_OMIT_mq_timedreceive_monotonic
WARP_API ssize_t mq_timedreceive_monotonic(mqd_t mq, char *buf, size_t len, unsigned *prio,
                                           const struct timespec *abs)
{
    REAL(mq_timedreceive_monotonic);
    if (abs == NULL) return real_mq_timedreceive_monotonic(mq, buf, len, prio, abs);
    return mq_recv_until(mq, buf, len, prio, CLOCK_MONOTONIC, abs);
}
#endif

#ifndef WARP_OMIT_mq_clockreceive
WARP_API ssize_t mq_clockreceive(mqd_t mq, char *buf, size_t len, unsigned *prio, clockid_t clock,
                                 const struct timespec *abs)
{
    REAL(mq_clockreceive);
    if (abs == NULL || !warp_virtual_clock(clock)) return real_mq_clockreceive(mq, buf, len, prio, clock, abs);
    return mq_recv_until(mq, buf, len, prio, clock, abs);
}
#endif

#ifndef WARP_OMIT_mq_timedsend
WARP_API int mq_timedsend(mqd_t mq, const char *buf, size_t len, unsigned prio, const struct timespec *abs)
{
    REAL(mq_timedsend);
    if (abs == NULL) return real_mq_timedsend(mq, buf, len, prio, abs);
    return mq_send_until(mq, buf, len, prio, CLOCK_REALTIME, abs);
}
#endif

#ifndef WARP_OMIT_mq_timedsend_monotonic
WARP_API int mq_timedsend_monotonic(mqd_t mq, const char *buf, size_t len, unsigned prio, const struct timespec *abs)
{
    REAL(mq_timedsend_monotonic);
    if (abs == NULL) return real_mq_timedsend_monotonic(mq, buf, len, prio, abs);
    return mq_send_until(mq, buf, len, prio, CLOCK_MONOTONIC, abs);
}
#endif

#ifndef WARP_OMIT_mq_clocksend
WARP_API int mq_clocksend(mqd_t mq, const char *buf, size_t len, unsigned prio, clockid_t clock,
                          const struct timespec *abs)
{
    REAL(mq_clocksend);
    if (abs == NULL || !warp_virtual_clock(clock)) return real_mq_clocksend(mq, buf, len, prio, clock, abs);
    return mq_send_until(mq, buf, len, prio, clock, abs);
}
#endif

/* --- poll and ppoll ----------------------------------------------------------- */

/* A try is libc's ppoll with a zero timeout (it never blocks), under the
 * caller's signal mask when ppoll was given one. */
struct poll_op {
    struct pollfd *fds;
    nfds_t n;
    const sigset_t *mask;
    int got;
};

static int poll_try(void *arg)
{
    struct poll_op *op = arg;
    REAL(ppoll);
    op->got = real_ppoll(op->fds, op->n, &zero_ts, op->mask);
    if (op->got > 0) return 0;
    return op->got == 0 ? WOULD_BLOCK : errno;
}

/* ppoll and pselect wait under the caller's signal mask. libc installs it
 * and blocks in one kernel call; libwarp cannot park and change the mask in
 * one step, so it blocks every signal from the try until the mask is
 * installed, and ends the wait with EINTR if a signal that mask lets through
 * arrived after the try. Limit: one that arrives in the instant between that
 * check and the mask change is handled before the park, and the wait then
 * runs to its deadline. In the counted shape only warpd's virtual timers send
 * signals, and warpd delivers them only while the thread is parked. */
static int timed_masked(const struct timespec *rel, const sigset_t *mask, try_fn attempt, void *arg)
{
    if (mask == NULL) return timed(CLOCK_MONOTONIC, 0, rel, attempt, arg);
    sigset_t all, old, pending;
    sigfillset(&all);
    pthread_sigmask(SIG_SETMASK, &all, &old);
    int r = attempt(arg); /* libc's ppoll or pselect, which installs the caller's mask for the try */
    if (r == WOULD_BLOCK) {
        int arrived = 0;
        sigemptyset(&pending);
        sigpending(&pending);
        for (int s = 1; s < NSIG; s++)
            if (sigismember(&pending, s) == 1 && sigismember(mask, s) == 0) arrived = 1;
        pthread_sigmask(SIG_SETMASK, mask, NULL); /* a signal that arrived is handled here */
        r = arrived ? EINTR : timed(CLOCK_MONOTONIC, 0, rel, attempt, arg);
    }
    pthread_sigmask(SIG_SETMASK, &old, NULL);
    return r;
}

/* A timeout libwarp handles: a timespec that is well formed and above zero.
 * Zero, negative and malformed values go to libc unchanged: they arm no
 * timeout that runs on real time (an immediate poll, an untimed wait or an
 * error, as libc decides). */
static int positive(const struct timespec *ts)
{
    return ts != NULL && ts->tv_sec >= 0 && ts->tv_nsec >= 0 && ts->tv_nsec < 1000000000L &&
           (ts->tv_sec > 0 || ts->tv_nsec > 0);
}

static int poll_until(struct pollfd *fds, nfds_t n, const struct timespec *rel, const sigset_t *mask)
{
    struct poll_op op = {.fds = fds, .n = n, .mask = mask, .got = 0};
    int r = timed_masked(rel, mask, poll_try, &op);
    if (r == 0) return op.got;
    if (r == ETIMEDOUT) {
        for (nfds_t i = 0; i < n; i++) fds[i].revents = 0;
        return 0;
    }
    return fail(r);
}

#ifndef WARP_OMIT_poll
WARP_API int poll(struct pollfd *fds, nfds_t n, int timeout_ms)
{
    REAL(poll);
    if (timeout_ms <= 0) return real_poll(fds, n, timeout_ms); /* untimed or immediate */
    struct timespec rel = {.tv_sec = timeout_ms / 1000, .tv_nsec = (long)(timeout_ms % 1000) * 1000000L};
    return poll_until(fds, n, &rel, NULL);
}
#endif

#ifndef WARP_OMIT_ppoll
WARP_API int ppoll(struct pollfd *fds, nfds_t n, const struct timespec *rel, const sigset_t *mask)
{
    REAL(ppoll);
    if (!positive(rel)) return real_ppoll(fds, n, rel, mask);
    return poll_until(fds, n, rel, mask);
}
#endif

/* --- select and pselect -------------------------------------------------------- */

/* A try is libc's pselect with a zero timeout on copies of the caller's sets;
 * the result is copied back only when something is ready. */
struct select_op {
    int nfds;
    fd_set *sets[3];  /* the caller's (or NULL) */
    fd_set *copy[3];  /* scratch of the same size */
    size_t bytes;
    const sigset_t *mask;
    int got;
};

static int select_try(void *arg)
{
    struct select_op *op = arg;
    REAL(pselect);
    for (int i = 0; i < 3; i++)
        if (op->sets[i] != NULL) memcpy(op->copy[i], op->sets[i], op->bytes);
    op->got = real_pselect(op->nfds, op->sets[0] ? op->copy[0] : NULL, op->sets[1] ? op->copy[1] : NULL,
                           op->sets[2] ? op->copy[2] : NULL, &zero_ts, op->mask);
    if (op->got == 0) return WOULD_BLOCK;
    if (op->got < 0) return errno;
    for (int i = 0; i < 3; i++)
        if (op->sets[i] != NULL) memcpy(op->sets[i], op->copy[i], op->bytes);
    return 0;
}

static int select_until(int nfds, fd_set *r, fd_set *w, fd_set *e, const struct timespec *rel, const sigset_t *mask)
{
    size_t words = nfds > 0 ? ((size_t)nfds + __NFDBITS - 1) / __NFDBITS : 1;
    size_t bytes = words * sizeof(__fd_mask);
    char *scratch = malloc(3 * bytes);
    if (scratch == NULL) return fail(ENOMEM);
    struct select_op op = {.nfds = nfds, .sets = {r, w, e}, .bytes = bytes, .mask = mask, .got = 0};
    for (int i = 0; i < 3; i++) op.copy[i] = (fd_set *)(void *)(scratch + (size_t)i * bytes);
    int res = timed_masked(rel, mask, select_try, &op);
    free(scratch);
    if (res == 0) return op.got;
    if (res == ETIMEDOUT) { /* nothing ready: the sets come back empty */
        for (int i = 0; i < 3; i++)
            if (op.sets[i] != NULL) memset(op.sets[i], 0, bytes);
        return 0;
    }
    return fail(res);
}

#ifndef WARP_OMIT_select
WARP_API int select(int nfds, fd_set *restrict r, fd_set *restrict w, fd_set *restrict e, struct timeval *restrict tv)
{
    REAL(select);
    if (tv == NULL || tv->tv_usec < 0 || tv->tv_usec >= 1000000) return real_select(nfds, r, w, e, tv);
    struct timespec rel = {.tv_sec = tv->tv_sec, .tv_nsec = (long)tv->tv_usec * 1000L};
    if (!positive(&rel)) return real_select(nfds, r, w, e, tv);
    return select_until(nfds, r, w, e, &rel, NULL);
}
#endif

#ifndef WARP_OMIT_pselect
WARP_API int pselect(int nfds, fd_set *restrict r, fd_set *restrict w, fd_set *restrict e,
                     const struct timespec *restrict ts, const sigset_t *restrict mask)
{
    REAL(pselect);
    if (!positive(ts)) return real_pselect(nfds, r, w, e, ts, mask);
    return select_until(nfds, r, w, e, ts, mask);
}
#endif

/* --- condition variables -------------------------------------------------------- */

/* The clock a condvar waits on, read the way QNX 8.0 libc's
 * pthread_cond_timedwait reads it: CLOCK_REALTIME for an object not yet
 * initialized (owner _NTO_SYNC_INITIALIZER), else __clockid without bit 30. */
static clockid_t cond_clock(const pthread_cond_t *cond)
{
    if (cond->__owner == _NTO_SYNC_INITIALIZER) return CLOCK_REALTIME;
    return (clockid_t)(cond->__u.__clockid & ~0x40000000);
}

/* No try: a condvar keeps no state to find already set. The mutex is let go
 * for the park and taken again before returning, as a real wait does, even
 * when the deadline has already passed. A cancellation pending at entry acts
 * at once; one that arrives during the park is held off and acted on once the
 * mutex is held again (at the deadline), so a cancelled waiter's cleanup runs
 * with the mutex locked, as POSIX requires. Limit: the condvar
 * itself is not watched, so a pthread_cond_signal from another thread or
 * process during the park is seen at the deadline (single-thread members,
 * the counted shape, have no one else to signal). */
static int cond_until(pthread_cond_t *cond, pthread_mutex_t *mutex, clockid_t clock, const struct timespec *abs)
{
    uint64_t deadline;
    int r = warp_deadline(clock, 1, abs, &deadline);
    if (r != 0) return r;
    (void)cond;
    pthread_testcancel(); /* a cancellation already pending acts now, with the mutex held */
    int cancel;
    pthread_setcancelstate(PTHREAD_CANCEL_DISABLE, &cancel);
    r = pthread_mutex_unlock(mutex);
    if (r != 0) { /* EPERM: the caller does not hold it */
        pthread_setcancelstate(cancel, NULL);
        return r;
    }
    int p = deadline > warp_elapsed() ? warp_park(deadline) : 0;
    r = pthread_mutex_lock(mutex);
    pthread_setcancelstate(cancel, NULL);
    if (r != 0) return r;
    pthread_testcancel();
    return p == EINTR ? 0 : ETIMEDOUT;
}

#ifndef WARP_OMIT_pthread_cond_timedwait
WARP_API int pthread_cond_timedwait(pthread_cond_t *cond, pthread_mutex_t *mutex, const struct timespec *abs)
{
    REAL(pthread_cond_timedwait);
    clockid_t clock = cond_clock(cond);
    if (abs == NULL || !warp_virtual_clock(clock)) return real_pthread_cond_timedwait(cond, mutex, abs);
    return cond_until(cond, mutex, clock, abs);
}
#endif

#ifndef WARP_OMIT_pthread_cond_clockwait
WARP_API int pthread_cond_clockwait(pthread_cond_t *cond, pthread_mutex_t *mutex, clockid_t clock,
                                    const struct timespec *abs)
{
    REAL(pthread_cond_clockwait);
    if (abs == NULL || !warp_virtual_clock(clock)) return real_pthread_cond_clockwait(cond, mutex, clock, abs);
    return cond_until(cond, mutex, clock, abs);
}
#endif
