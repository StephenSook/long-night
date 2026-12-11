/* P3 / P10 probe: an LD_PRELOAD library that counts calls to libc time functions.
 *
 * Every wrapper counts the call and forwards to the next definition found by
 * dlsym(RTLD_NEXT). A program can call p3count_step(label) (looked up with
 * dlsym, so it also runs without the preload) to print which wrappers fired
 * since its last step, which shows calls made inside libc and libc++ too.
 *
 * P10 only: if P3_FAKE_OFFSET_S is set, wall and monotonic clock reads that go
 * through these wrappers are shifted by that many seconds, so a log line's
 * timestamp shows whether it came through the interposed path.
 *
 * Probe code, not libwarp. Built with qcc for QNX 8.0 x86_64.
 */
#include <dlfcn.h>
#include <errno.h>
#include <mqueue.h>
#include <poll.h>
#include <pthread.h>
#include <semaphore.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/select.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#define FUNCS(X) \
    X(clock_gettime) X(clock_gettime_ns) X(clock_gettime_mon_ns) X(clock_gettime_rt_ns) \
    X(time) X(gettimeofday) X(ClockTime) X(ClockTime_r) \
    X(nanosleep) X(clock_nanosleep) X(nanosleep_abs) X(nanosleep_rel) X(sleep) X(usleep) \
    X(TimerTimeout) X(TimerTimeout_r) X(timer_timeout) X(timer_timeout_r) \
    X(timer_create) X(timer_settime) X(timer_gettime) X(TimerCreate) X(TimerCreate_r) \
    X(TimerSettime) X(TimerSettime_r) X(alarm) \
    X(sem_timedwait) X(sem_timedwait_monotonic) X(sem_clockwait) \
    X(pthread_cond_timedwait) X(pthread_cond_clockwait) X(pthread_cond_wait) \
    X(pthread_mutex_timedlock) X(pthread_mutex_timedlock_monotonic) \
    X(SyncCondvarWait) X(SyncCondvarWait_r) X(SyncSemWait) X(SyncSemWait_r) \
    X(poll) X(select) X(pselect) X(sigtimedwait) X(mq_timedreceive) \
    X(MsgRegisterEvent) X(MsgDeliverEvent)

#define ENUM(n) F_##n,
enum { FUNCS(ENUM) NF };
#define NAME(n) #n,
static const char *const names[NF] = { FUNCS(NAME) };

static atomic_ulong counts[NF];
static unsigned long seen[NF];
static long long fake_ns;

static void *next_sym(const char *name)
{
    void *p = dlsym(RTLD_NEXT, name);
    if (p == NULL) {
        fprintf(stderr, "p3count: dlsym(RTLD_NEXT, %s) failed\n", name);
        abort();
    }
    return p;
}

#define REAL(n) \
    static __typeof__(&n) real_; \
    if (real_ == NULL) real_ = (__typeof__(&n))next_sym(#n); \
    atomic_fetch_add(&counts[F_##n], 1)

static void shift_ts(clockid_t id, struct timespec *ts)
{
    if (fake_ns == 0 || ts == NULL || (id != CLOCK_REALTIME && id != CLOCK_MONOTONIC)) return;
    long long ns = (long long)ts->tv_sec * 1000000000LL + ts->tv_nsec + fake_ns;
    ts->tv_sec = ns / 1000000000LL;
    ts->tv_nsec = ns % 1000000000LL;
}

__attribute__((constructor)) static void p3count_init(void)
{
    const char *s = getenv("P3_FAKE_OFFSET_S");
    if (s != NULL) fake_ns = atoll(s) * 1000000000LL;
    fprintf(stderr, "p3count: loaded, %d wrappers, fake offset %lld s\n", NF, fake_ns / 1000000000LL);
}

void p3count_step(const char *label)
{
    char line[1024];
    int n = snprintf(line, sizeof line, "STEP %s:", label);
    for (int i = 0; i < NF; i++) {
        unsigned long c = atomic_load(&counts[i]);
        if (c != seen[i] && n < (int)sizeof line - 48)
            n += snprintf(line + n, sizeof line - n, " %s+%lu", names[i], c - seen[i]);
        seen[i] = c;
    }
    fprintf(stderr, "%s\n", line);
}

__attribute__((destructor)) static void p3count_fini(void)
{
    fprintf(stderr, "p3count: totals:");
    for (int i = 0; i < NF; i++) {
        unsigned long c = atomic_load(&counts[i]);
        if (c) fprintf(stderr, " %s=%lu", names[i], c);
    }
    fprintf(stderr, "\n");
}

/* Clock reads */
int clock_gettime(clockid_t id, struct timespec *ts)
{
    REAL(clock_gettime);
    int r = real_(id, ts);
    if (r == 0) shift_ts(id, ts);
    return r;
}
int clock_gettime_ns(clockid_t id, _Uint64t *now)
{
    REAL(clock_gettime_ns);
    int r = real_(id, now);
    if (r == 0 && now && (id == CLOCK_REALTIME || id == CLOCK_MONOTONIC)) *now += fake_ns;
    return r;
}
_Uint64t clock_gettime_mon_ns(void) { REAL(clock_gettime_mon_ns); return real_() + fake_ns; }
_Uint64t clock_gettime_rt_ns(void) { REAL(clock_gettime_rt_ns); return real_() + fake_ns; }
time_t time(time_t *t)
{
    REAL(time);
    time_t r = real_(NULL) + (time_t)(fake_ns / 1000000000LL);
    if (t) *t = r;
    return r;
}
int gettimeofday(struct timeval *tv, void *tz)
{
    REAL(gettimeofday);
    int r = real_(tv, tz);
    if (r == 0 && tv) tv->tv_sec += (time_t)(fake_ns / 1000000000LL);
    return r;
}
int ClockTime(clockid_t id, const _Uint64t *nw, _Uint64t *old) { REAL(ClockTime); return real_(id, nw, old); }
int ClockTime_r(clockid_t id, const _Uint64t *nw, _Uint64t *old) { REAL(ClockTime_r); return real_(id, nw, old); }

/* Sleeps and kernel timeouts */
int nanosleep(const struct timespec *rq, struct timespec *rm) { REAL(nanosleep); return real_(rq, rm); }
int clock_nanosleep(clockid_t id, int fl, const struct timespec *rq, struct timespec *rm) { REAL(clock_nanosleep); return real_(id, fl, rq, rm); }
int nanosleep_abs(clockid_t id, const struct timespec *rq) { REAL(nanosleep_abs); return real_(id, rq); }
int nanosleep_rel(clockid_t id, const struct timespec *rq, struct timespec *rm) { REAL(nanosleep_rel); return real_(id, rq, rm); }
unsigned sleep(unsigned s) { REAL(sleep); return real_(s); }
int usleep(useconds_t u) { REAL(usleep); return real_(u); }
int TimerTimeout(clockid_t id, _Uint32t fl, const struct sigevent *ev, const _Uint64t *nt, _Uint64t *ot) { REAL(TimerTimeout); return real_(id, fl, ev, nt, ot); }
int TimerTimeout_r(clockid_t id, _Uint32t fl, const struct sigevent *ev, const _Uint64t *nt, _Uint64t *ot) { REAL(TimerTimeout_r); return real_(id, fl, ev, nt, ot); }
int timer_timeout(clockid_t id, unsigned fl, const struct sigevent *ev, const struct timespec *nt, struct timespec *ot) { REAL(timer_timeout); return real_(id, fl, ev, nt, ot); }
int timer_timeout_r(clockid_t id, unsigned fl, const struct sigevent *ev, const struct timespec *nt, struct timespec *ot) { REAL(timer_timeout_r); return real_(id, fl, ev, nt, ot); }

/* Timers */
int timer_create(clockid_t id, struct sigevent *ev, timer_t *t) { REAL(timer_create); return real_(id, ev, t); }
int timer_settime(timer_t t, int fl, const struct itimerspec *v, struct itimerspec *o) { REAL(timer_settime); return real_(t, fl, v, o); }
int timer_gettime(timer_t t, struct itimerspec *v) { REAL(timer_gettime); return real_(t, v); }
int TimerCreate(clockid_t id, const struct sigevent *ev) { REAL(TimerCreate); return real_(id, ev); }
int TimerCreate_r(clockid_t id, const struct sigevent *ev) { REAL(TimerCreate_r); return real_(id, ev); }
int TimerSettime(timer_t t, int fl, const struct _itimer *v, struct _itimer *o) { REAL(TimerSettime); return real_(t, fl, v, o); }
int TimerSettime_r(timer_t t, int fl, const struct _itimer *v, struct _itimer *o) { REAL(TimerSettime_r); return real_(t, fl, v, o); }
unsigned alarm(unsigned s) { REAL(alarm); return real_(s); }

/* Timed waits */
int sem_timedwait(sem_t *s, const struct timespec *a) { REAL(sem_timedwait); return real_(s, a); }
int sem_timedwait_monotonic(sem_t *s, const struct timespec *a) { REAL(sem_timedwait_monotonic); return real_(s, a); }
int sem_clockwait(sem_t *const s, clockid_t c, const struct timespec *a) { REAL(sem_clockwait); return real_(s, c, a); }
int pthread_cond_timedwait(pthread_cond_t *c, pthread_mutex_t *m, const struct timespec *a) { REAL(pthread_cond_timedwait); return real_(c, m, a); }
int pthread_cond_clockwait(pthread_cond_t *c, pthread_mutex_t *m, clockid_t k, const struct timespec *a) { REAL(pthread_cond_clockwait); return real_(c, m, k, a); }
int pthread_cond_wait(pthread_cond_t *c, pthread_mutex_t *m) { REAL(pthread_cond_wait); return real_(c, m); }
int pthread_mutex_timedlock(pthread_mutex_t *m, const struct timespec *a) { REAL(pthread_mutex_timedlock); return real_(m, a); }
int pthread_mutex_timedlock_monotonic(pthread_mutex_t *m, const struct timespec *a) { REAL(pthread_mutex_timedlock_monotonic); return real_(m, a); }
int SyncCondvarWait(sync_t *s, sync_t *m) { REAL(SyncCondvarWait); return real_(s, m); }
int SyncCondvarWait_r(sync_t *s, sync_t *m) { REAL(SyncCondvarWait_r); return real_(s, m); }
int SyncSemWait(sync_t *s, int t) { REAL(SyncSemWait); return real_(s, t); }
int SyncSemWait_r(sync_t *s, int t) { REAL(SyncSemWait_r); return real_(s, t); }
int poll(struct pollfd *f, nfds_t n, int ms) { REAL(poll); return real_(f, n, ms); }
int select(int n, fd_set *r, fd_set *w, fd_set *e, struct timeval *t) { REAL(select); return real_(n, r, w, e, t); }
int pselect(int n, fd_set *r, fd_set *w, fd_set *e, const struct timespec *t, const sigset_t *s) { REAL(pselect); return real_(n, r, w, e, t, s); }
int sigtimedwait(const sigset_t *s, siginfo_t *i, const struct timespec *t) { REAL(sigtimedwait); return real_(s, i, t); }
ssize_t mq_timedreceive(mqd_t q, char *p, size_t l, unsigned *pr, const struct timespec *a) { REAL(mq_timedreceive); return real_(q, p, l, pr, a); }

/* Event registration and delivery */
int MsgRegisterEvent(struct sigevent *ev, int coid) { REAL(MsgRegisterEvent); return real_(ev, coid); }
int MsgDeliverEvent(rcvid_t r, const struct sigevent *ev) { REAL(MsgDeliverEvent); return real_(r, ev); }
