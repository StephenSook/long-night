/* wraptest: one on-target test per libwarp wrapper.
 *
 * Usage: wraptest <wrapper>   (run as the only member of a fresh warpd)
 * Prints "PASS <wrapper>" and exits 0, or "FAIL <wrapper>: why" and exits 1.
 *
 * A fresh warpd starts at virtual elapsed 0, CLOCK_MONOTONIC = 1 s and
 * CLOCK_REALTIME = 2027-01-01T00:00:00Z (or warpd --epoch; the wait tests
 * read the clock instead of assuming it), and every wait ends exactly at its
 * virtual deadline, so each test asserts exact values. Run against the mutant
 * library that leaves the wrapper out, the same test must FAIL: the call then
 * reaches libc and real time. tests/guest/coverage.py runs both.
 *
 * Test program only, not for real-world use.
 */
#include <errno.h>
#include <fcntl.h>
#include <mqueue.h>
#include <poll.h>
#include <pthread.h>
#include <semaphore.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/select.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#define NS 1000000000ULL
#define EPOCH 1798761600ULL /* 2027-01-01T00:00:00Z, warpd's default */
#define MONO0 NS            /* warpd's CLOCK_MONOTONIC base */

static const char *name;

/* A test that could not set itself up (a pipe, a queue, a channel): exit 2,
 * which is neither a pass nor a red run's FAIL. */
__attribute__((format(printf, 1, 2), noreturn)) static void broken(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    printf("ERROR %s: ", name);
    vprintf(fmt, ap);
    printf("\n");
    va_end(ap);
    exit(2);
}

__attribute__((format(printf, 1, 2))) static int fail(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    printf("FAIL %s: ", name);
    vprintf(fmt, ap);
    printf("\n");
    va_end(ap);
    return 1;
}

static uint64_t mono(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * NS + (uint64_t)ts.tv_nsec;
}

/* Expect CLOCK_MONOTONIC to read exactly want. */
static int at(uint64_t want)
{
    uint64_t got = mono();
    return got == want ? 0 : fail("monotonic %llu ns, expected %llu ns", (unsigned long long)got, (unsigned long long)want);
}

static int t_clock_gettime(void)
{
    struct timespec m, r;
    if (clock_gettime(CLOCK_MONOTONIC, &m) != 0 || clock_gettime(CLOCK_REALTIME, &r) != 0)
        return fail("clock_gettime returned an error ");
    if ((uint64_t)m.tv_sec * NS + (uint64_t)m.tv_nsec != MONO0)
        return fail("monotonic %llu.%09llu, expected 1.000000000", (unsigned long long)m.tv_sec, (unsigned long long)m.tv_nsec);
    if ((uint64_t)r.tv_sec != EPOCH || r.tv_nsec != 0)
        return fail("realtime %llu.%09llu, expected the 2027 epoch", (unsigned long long)r.tv_sec, (unsigned long long)r.tv_nsec);
    return 0;
}

static int t_time(void)
{
    time_t out = 0, t = time(&out);
    if ((uint64_t)t != EPOCH || out != t) return fail("time() %llu, expected %llu", (unsigned long long)t, (unsigned long long)EPOCH);
    return 0;
}

static int t_gettimeofday(void)
{
    struct timeval tv;
    if (gettimeofday(&tv, NULL) != 0) return fail("error ");
    if ((uint64_t)tv.tv_sec != EPOCH || tv.tv_usec != 0)
        return fail("%llu s %llu us, expected the 2027 epoch", (unsigned long long)tv.tv_sec, (unsigned long long)tv.tv_usec);
    return 0;
}

static int t_ClockTime(void)
{
    _Uint64t old = 0, set = 5 * NS;
    if (ClockTime(CLOCK_REALTIME, NULL, &old) != 0) return fail("read failed, errno %llu", (unsigned long long)errno);
    if (old != EPOCH * NS) return fail("read %llu, expected %llu", (unsigned long long)old, EPOCH * NS);
    if (ClockTime(CLOCK_MONOTONIC, NULL, &old) != 0 || old != MONO0) return fail("monotonic %llu, expected %llu", (unsigned long long)old, MONO0);
    errno = 0;
    if (ClockTime(CLOCK_REALTIME, &set, NULL) != -1 || errno != EPERM)
        return fail("set was not refused with EPERM (errno %llu)", (unsigned long long)errno);
    return 0;
}

static int t_ClockTime_r(void)
{
    _Uint64t old = 0, set = 5 * NS;
    int r = ClockTime_r(CLOCK_REALTIME, NULL, &old);
    if (r != 0 || old != EPOCH * NS) return fail("read %llu (rc %d)", (unsigned long long)old, r);
    r = ClockTime_r(CLOCK_REALTIME, &set, NULL);
    if (r != -EPERM) return fail("set returned %d, expected -EPERM", r);
    return 0;
}

static void on_signal(int sig, siginfo_t *info, void *context)
{
    (void)sig;
    (void)info;
    (void)context;
}

static int t_clock_nanosleep(void)
{
    struct timespec rel = {.tv_sec = 2, .tv_nsec = 0};
    if (clock_nanosleep(CLOCK_MONOTONIC, 0, &rel, NULL) != 0) return fail("relative sleep failed");
    if (at(MONO0 + 2 * NS)) return 1;
    struct timespec abs = {.tv_sec = 5, .tv_nsec = 250000000};
    if (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &abs, NULL) != 0) return fail("absolute sleep failed");
    if (at(5 * NS + 250000000ULL)) return 1;
    /* A sleep of almost 2^64 ns never ends by itself, and the clock does not run to the
     * end of its 64 bits. The kernel's alarm() (real time, not wrapped) ends it. */
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_sigaction = on_signal;
    sigaction(SIGALRM, &sa, NULL);
    struct timespec far = {.tv_sec = 18446744073LL, .tv_nsec = 0};
    alarm(2);
    int r = clock_nanosleep(CLOCK_MONOTONIC, 0, &far, NULL);
    if (r != EINTR) return fail("a sleep of almost 2^64 ns returned %d, clock %llu ns", r, (unsigned long long)mono());
    return at(5 * NS + 250000000ULL);
}

static int t_nanosleep(void)
{
    struct timespec rq = {.tv_sec = 2, .tv_nsec = 500};
    if (nanosleep(&rq, NULL) != 0) return fail("errno %llu", (unsigned long long)errno);
    return at(MONO0 + 2 * NS + 500);
}

static int t_sleep(void)
{
    unsigned left = sleep(2);
    if (left != 0) return fail("%u seconds left", left);
    return at(MONO0 + 2 * NS);
}

static int t_usleep(void)
{
    if (usleep(1500000) != 0) return fail("errno %llu", (unsigned long long)errno);
    return at(MONO0 + 1500000000ULL);
}

/* A timer on CLOCK_MONOTONIC that raises SIGUSR1, which the test waits for. */
static int make_timer(timer_t *t, sigset_t *set)
{
    sigemptyset(set);
    sigaddset(set, SIGUSR1);
    sigprocmask(SIG_BLOCK, set, NULL);
    struct sigevent ev;
    SIGEV_SIGNAL_INIT(&ev, SIGUSR1);
    if (timer_create(CLOCK_MONOTONIC, &ev, t) != 0) return fail("timer_create errno %llu", (unsigned long long)errno);
    return 0;
}

static int arm(timer_t t, uint64_t first, uint64_t every)
{
    struct itimerspec its;
    memset(&its, 0, sizeof its);
    its.it_value.tv_sec = (time_t)(first / NS);
    its.it_value.tv_nsec = (long)(first % NS);
    its.it_interval.tv_sec = (time_t)(every / NS);
    its.it_interval.tv_nsec = (long)(every % NS);
    if (timer_settime(t, 0, &its, NULL) != 0) return fail("timer_settime errno %llu", (unsigned long long)errno);
    return 0;
}

static int t_timer_create(void)
{
    timer_t t;
    sigset_t set;
    int sig = 0;
    if (make_timer(&t, &set) || arm(t, 3 * NS, 0)) return 1;
    if (sigwait(&set, &sig) != 0 || sig != SIGUSR1) return fail("sigwait got %llu", (unsigned long long)sig);
    if (at(MONO0 + 3 * NS)) return 1;
    if (timer_delete(t) != 0) return fail("timer_delete errno %d", errno);
    /* Deleted timers and refused creations give their place back. */
    for (int i = 0; i < 1500; i++) {
        struct sigevent thread;
        SIGEV_THREAD_INIT(&thread, NULL, 0, NULL);
        if (timer_create(CLOCK_MONOTONIC, &thread, &t) != -1 || errno != ENOTSUP)
            return fail("creation %d with SIGEV_THREAD: errno %d, expected ENOTSUP", i + 1, errno);
        if (make_timer(&t, &set)) return 1;
        if (timer_delete(t) != 0) return fail("deletion %d: errno %d", i + 1, errno);
    }
    /* Equal deadlines go in creation order, also when the later timer takes a
     * deleted one's place: a, b, a deleted, c, so b before c. */
    timer_t a, b, c;
    struct sigevent ev;
    sigset_t both;
    if (make_timer(&a, &set) || make_timer(&b, &set)) return 1;
    if (timer_delete(a) != 0) return fail("deleting the first of two: errno %d", errno);
    sigemptyset(&both);
    sigaddset(&both, SIGUSR1);
    sigaddset(&both, SIGUSR2);
    sigprocmask(SIG_BLOCK, &both, NULL);
    SIGEV_SIGNAL_INIT(&ev, SIGUSR2);
    if (timer_create(CLOCK_MONOTONIC, &ev, &c) != 0) return fail("timer_create errno %d", errno);
    if (arm(c, 2 * NS, 0) || arm(b, 2 * NS, 0)) return 1;
    int first = 0, second = 0;
    if (sigwait(&both, &first) != 0 || sigwait(&both, &second) != 0) return fail("sigwait failed");
    if (first != SIGUSR1 || second != SIGUSR2)
        return fail("equal deadlines: signals %d then %d, expected %d then %d", first, second, SIGUSR1, SIGUSR2);
    return at(MONO0 + 5 * NS);
}

static int t_timer_settime(void)
{
    timer_t t;
    sigset_t set;
    int sig = 0;
    if (make_timer(&t, &set) || arm(t, NS, NS)) return 1;
    for (int i = 1; i <= 3; i++) {
        if (sigwait(&set, &sig) != 0 || sig != SIGUSR1) return fail("sigwait got %llu", (unsigned long long)sig);
        if (at(MONO0 + (uint64_t)i * NS)) return 1;
    }
    /* 2^64 ns, as a value or an interval, means far away, not zero: the timer stays armed. */
    struct itimerspec its, left;
    memset(&its, 0, sizeof its);
    its.it_value.tv_sec = 18446744073LL;
    its.it_value.tv_nsec = 709551616L;
    its.it_interval = its.it_value;
    if (timer_settime(t, 0, &its, NULL) != 0) return fail("2^64 ns: errno %d", errno);
    if (timer_gettime(t, &left) != 0) return fail("timer_gettime errno %d", errno);
    if (left.it_value.tv_sec < 18000000000LL) return fail("2^64 ns: %lld s left", (long long)left.it_value.tv_sec);
    if (left.it_interval.tv_sec < 18000000000LL)
        return fail("2^64 ns: interval reads back %lld s", (long long)left.it_interval.tv_sec);
    /* An interval whose second deadline does not fit: one signal, and time goes on as usual. */
    its.it_value.tv_sec = 1;
    its.it_value.tv_nsec = 0;
    if (timer_settime(t, 0, &its, NULL) != 0) return fail("a long interval: errno %d", errno);
    if (sigwait(&set, &sig) != 0 || sig != SIGUSR1) return fail("sigwait got %d", sig);
    struct timespec five = {.tv_sec = 5, .tv_nsec = 0};
    if (clock_nanosleep(CLOCK_MONOTONIC, 0, &five, NULL) != 0) return fail("sleep interrupted");
    if (at(MONO0 + 9 * NS)) return 1;
    /* With nothing else due, time still does not run to the end of 64 bits: the
     * far timer never fires and the clock stands still. The kernel's alarm()
     * (real time, not wrapped) ends the wait. */
    its.it_value = its.it_interval;
    if (timer_settime(t, 0, &its, NULL) != 0) return fail("2^64 ns again: errno %d", errno);
    sigaddset(&set, SIGALRM);
    sigprocmask(SIG_BLOCK, &set, NULL);
    alarm(2);
    if (sigwait(&set, &sig) != 0 || sig != SIGALRM)
        return fail("a timer 2^64 ns away fired: signal %d, clock %llu ns", sig, (unsigned long long)mono());
    return at(MONO0 + 9 * NS);
}

static int t_timer_gettime(void)
{
    timer_t t;
    sigset_t set;
    if (make_timer(&t, &set) || arm(t, 7 * NS, 2 * NS)) return 1;
    struct itimerspec its;
    if (timer_gettime(t, &its) != 0) return fail("errno %llu", (unsigned long long)errno);
    if (its.it_value.tv_sec != 7 || its.it_value.tv_nsec != 0 || its.it_interval.tv_sec != 2 || its.it_interval.tv_nsec != 0)
        return fail("value %llu s, interval %llu s; expected 7 and 2", (unsigned long long)its.it_value.tv_sec,
                    (unsigned long long)its.it_interval.tv_sec);
    return 0;
}

static int t_timer_getoverrun(void)
{
    timer_t t;
    sigset_t set;
    int sig = 0;
    if (make_timer(&t, &set) || arm(t, NS, 0)) return 1;
    if (sigwait(&set, &sig) != 0) return fail("sigwait failed");
    int n = timer_getoverrun(t);
    if (n != 0) return fail("overrun %d (errno %d), expected 0", n, errno);
    /* Five expirations with the signal blocked: one signal, and four overruns
     * until they are read. The kernel's own timers give the same counts
     * (tests/guest/timer_compare.c). */
    if (arm(t, NS, NS)) return 1;
    struct timespec rq = {.tv_sec = 5, .tv_nsec = 500000000};
    if (clock_nanosleep(CLOCK_MONOTONIC, 0, &rq, NULL) != 0) return fail("sleep interrupted");
    if (sigwait(&set, &sig) != 0) return fail("sigwait failed");
    sigset_t pending;
    sigpending(&pending);
    if (sigismember(&pending, SIGUSR1)) return fail("a second signal is pending");
    if ((n = timer_getoverrun(t)) != 4) return fail("overrun %d after 5 expirations, expected 4", n);
    if ((n = timer_getoverrun(t)) != 0) return fail("overrun %d when read again, expected 0", n);
    if (at(MONO0 + NS + 5 * NS + 500000000ULL)) return 1;
    if (timer_delete(t) != 0) return fail("timer_delete errno %d", errno);
    /* With an SA_SIGINFO handler the kernel queues every signal it is sent. A
     * timer still leaves one, and the rest are overruns. */
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_sigaction = on_signal;
    sa.sa_flags = SA_SIGINFO;
    sigaction(SIGUSR1, &sa, NULL);
    struct sigevent ev;
    SIGEV_SIGNAL_CODE_INIT(&ev, SIGUSR1, 0, SI_MINAVAIL);
    if (timer_create(CLOCK_MONOTONIC, &ev, &t) != 0) return fail("timer_create errno %d", errno);
    if (arm(t, NS, NS)) return 1;
    if (clock_nanosleep(CLOCK_MONOTONIC, 0, &rq, NULL) != 0) return fail("sleep interrupted");
    int taken = 0;
    for (; sigpending(&pending) == 0 && sigismember(&pending, SIGUSR1); taken++) sigwait(&set, &sig);
    n = timer_getoverrun(t);
    return taken == 1 && n == 4 ? 0 : fail("SA_SIGINFO: %d signals and overrun %d after 5 expirations, expected 1 and 4", taken, n);
}

static int t_timer_delete(void)
{
    timer_t t;
    sigset_t set;
    if (make_timer(&t, &set) || arm(t, 4 * NS, 0)) return 1;
    if (timer_delete(t) != 0) return fail("errno %llu", (unsigned long long)errno);
    /* A deleted timer must never fire: a sleep past its expiry ends on time. */
    struct timespec rq = {.tv_sec = 6, .tv_nsec = 0};
    if (clock_nanosleep(CLOCK_MONOTONIC, 0, &rq, NULL) != 0) return fail("sleep interrupted");
    sigset_t pending;
    sigpending(&pending);
    if (sigismember(&pending, SIGUSR1)) return fail("deleted timer still fired");
    if (at(MONO0 + 6 * NS)) return 1;
    /* The deleted timer's id stays dead: a late request with it must not reach
     * the timer that now has its place. */
    timer_t next;
    struct itimerspec its = {.it_value = {.tv_sec = 1}, .it_interval = {.tv_sec = 0}};
    if (make_timer(&next, &set)) return 1;
    if (next == t) return fail("a new timer got the deleted one's id");
    if (timer_settime(t, 0, &its, NULL) != -1 || errno != EINVAL) return fail("settime on a deleted timer: errno %d", errno);
    if (timer_gettime(t, &its) != -1 || errno != EINVAL) return fail("gettime on a deleted timer: errno %d", errno);
    if (timer_getoverrun(t) != -1 || errno != EINVAL) return fail("getoverrun on a deleted timer: errno %d", errno);
    if (timer_delete(t) != -1 || errno != EINVAL) return fail("a second delete: errno %d", errno);
    if (timer_gettime(next, &its) != 0 || its.it_value.tv_sec != 0 || its.it_value.tv_nsec != 0)
        return fail("a request for the deleted timer armed the new one");
    return 0;
}

static int t_delay(void)
{
    unsigned left = delay(1500);
    if (left != 0) return fail("%u ms left", left);
    return at(MONO0 + 1500000000ULL);
}

/* --- TimerTimeout: the sleep form, then an immediate timeout on MsgReceive --- */

#define TT(use_r, ...) ((use_r) ? TimerTimeout_r(__VA_ARGS__) : TimerTimeout(__VA_ARGS__))

/* Arm a timeout for the next kernel call and make that call a MsgReceive on
 * a channel nobody sends to. Nothing may run between the two calls. */
static int receive_times_out(int use_r, int chid, clockid_t c, unsigned flags, _Uint64t nt)
{
    char buf[16];
    int r = TT(use_r, c, flags, NULL, &nt, NULL);
    errno = 0;
    long got = MsgReceive(chid, buf, sizeof buf, NULL);
    int e = errno;
    if (r < 0) return fail("arming returned %d (errno %d)", r, e);
    if (got != -1 || e != ETIMEDOUT) return fail("MsgReceive returned %ld, errno %d; want ETIMEDOUT", got, e);
    return 0;
}

static int tt_case(int use_r)
{
    int chid = ChannelCreate(0);
    if (chid == -1) broken("ChannelCreate errno %d", errno);
    _Uint64t nt, ot = 99;
    /* A timeout armed and not yet used must not cut a sleep short: a real
     * sleep-form call replaces it, and libwarp's makes one before parking
     * (without it the park on warpd would take the armed timeout). */
    int r = TT(use_r, CLOCK_MONOTONIC, _NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY, NULL, NULL, NULL);
    nt = 1 * NS;
    int r2 = TT(use_r, CLOCK_MONOTONIC, _NTO_TIMEOUT_NANOSLEEP, NULL, &nt, NULL);
    if (r < 0 || r2 != 0) return fail("armed then slept: rc %d then %d (errno %d)", r, r2, errno);
    if (at(MONO0 + NS)) return 1;
    /* An immediate timeout: MsgReceive times out at once, the clock unchanged. */
    r = TT(use_r, CLOCK_MONOTONIC, _NTO_TIMEOUT_RECEIVE, NULL, &(_Uint64t){0}, NULL);
    long got = MsgReceive(chid, &nt, sizeof nt, NULL);
    if (r < 0 || got != -1) return fail("first immediate timeout: rc %d, MsgReceive %ld", r, got);
    if (at(MONO0 + NS)) return 1;
    /* The sleep form, relative then absolute. */
    nt = 2 * NS + 7;
    r = TT(use_r, CLOCK_MONOTONIC, _NTO_TIMEOUT_NANOSLEEP, NULL, &nt, &ot);
    if (r != 0) return fail("relative sleep returned %d (errno %d)", r, errno);
    if (ot != 0) return fail("relative sleep left %llu ns", (unsigned long long)ot);
    if (at(MONO0 + 3 * NS + 7)) return 1;
    nt = 5 * NS + 250000000ULL;
    r = TT(use_r, CLOCK_MONOTONIC, _NTO_TIMEOUT_NANOSLEEP | TIMER_ABSTIME, NULL, &nt, NULL);
    if (r != 0) return fail("absolute sleep returned %d (errno %d)", r, errno);
    if (at(5 * NS + 250000000ULL)) return 1;
    if (receive_times_out(use_r, chid, CLOCK_MONOTONIC, _NTO_TIMEOUT_RECEIVE, 0)) return 1;
    if (at(5 * NS + 250000000ULL)) return 1;
    /* An absolute CLOCK_REALTIME deadline one second ago on the virtual clock
     * (coverage runs this row with warpd --epoch at 2100, far ahead of the
     * real clock, where the kernel would wait for decades): MsgReceive times
     * out at once. */
    struct timespec rt;
    clock_gettime(CLOCK_REALTIME, &rt);
    nt = (uint64_t)rt.tv_sec * NS + (uint64_t)rt.tv_nsec - NS;
    if (receive_times_out(use_r, chid, CLOCK_REALTIME, _NTO_TIMEOUT_RECEIVE | TIMER_ABSTIME, nt)) return 1;
    return at(5 * NS + 250000000ULL);
}

static int t_TimerTimeout(void) { return tt_case(0); }
static int t_TimerTimeout_r(void) { return tt_case(1); }

/* --- timed waits ----------------------------------------------------------- */

/* An absolute deadline `after` ns from now on clock c, from the clock itself. */
static struct timespec in(clockid_t c, uint64_t after)
{
    struct timespec ts;
    clock_gettime(c, &ts);
    uint64_t ns = (uint64_t)ts.tv_sec * NS + (uint64_t)ts.tv_nsec + after;
    ts.tv_sec = (time_t)(ns / NS);
    ts.tv_nsec = (long)(ns % NS);
    return ts;
}

/* Expect rc -1 with errno ETIMEDOUT. */
static int timed_out(long rc, const char *what)
{
    return rc == -1 && errno == ETIMEDOUT ? 0 : fail("%s returned %ld, errno %d; want ETIMEDOUT", what, rc, errno);
}

enum { SEM_RT, SEM_MONO, SEM_CLOCK, SEM_NP };

static int sem_case(int kind)
{
    sem_t s;
    if (sem_init(&s, 0, 1) != 0) broken("sem_init errno %d", errno);
    clockid_t c = kind == SEM_RT ? CLOCK_REALTIME : CLOCK_MONOTONIC;
    for (int round = 0; round < 2; round++) {
        uint64_t before = mono();
        struct timespec ts = in(c, round == 0 ? 3 * NS : 2 * NS);
        errno = 0;
        int r = kind == SEM_RT ? sem_timedwait(&s, &ts)
              : kind == SEM_MONO ? sem_timedwait_monotonic(&s, &ts)
              : kind == SEM_CLOCK ? sem_clockwait(&s, CLOCK_MONOTONIC, &ts)
              : sem_timedwait_np(&s, &ts, CLOCK_MONOTONIC);
        if (round == 0) { /* posted: returns at once */
            if (r != 0) return fail("posted semaphore: rc %d errno %d", r, errno);
            if (at(before)) return 1;
        } else { /* empty: times out at the deadline */
            if (timed_out(r, "empty semaphore")) return 1;
            if (at(before + 2 * NS)) return 1;
        }
    }
    return 0;
}

static int t_sem_timedwait(void) { return sem_case(SEM_RT); }
static int t_sem_timedwait_monotonic(void) { return sem_case(SEM_MONO); }
static int t_sem_clockwait(void) { return sem_case(SEM_CLOCK); }
static int t_sem_timedwait_np(void) { return sem_case(SEM_NP); }

enum { MQ_RT, MQ_MONO, MQ_CLOCK };

static mqd_t mq_new(long maxmsg)
{
    char qname[40];
    snprintf(qname, sizeof qname, "/lnwraptest-%d", (int)getpid());
    struct mq_attr a;
    memset(&a, 0, sizeof a);
    a.mq_maxmsg = maxmsg;
    a.mq_msgsize = 16;
    mq_unlink(qname);
    mqd_t q = mq_open(qname, O_CREAT | O_RDWR, 0600, &a);
    mq_unlink(qname); /* the descriptor keeps it alive */
    return q;
}

static int mq_recv_case(int kind)
{
    mqd_t q = mq_new(4);
    if (q == (mqd_t)-1) broken("mq_open errno %d", errno);
    if (mq_send(q, "hi", 3, 0) != 0) broken("mq_send errno %d", errno);
    clockid_t c = kind == MQ_RT ? CLOCK_REALTIME : CLOCK_MONOTONIC;
    char buf[16];
    unsigned prio = 9;
    for (int round = 0; round < 2; round++) {
        uint64_t before = mono();
        struct timespec ts = in(c, round == 0 ? 3 * NS : 2 * NS);
        errno = 0;
        ssize_t n = kind == MQ_RT ? mq_timedreceive(q, buf, sizeof buf, &prio, &ts)
                  : kind == MQ_MONO ? mq_timedreceive_monotonic(q, buf, sizeof buf, &prio, &ts)
                  : mq_clockreceive(q, buf, sizeof buf, &prio, CLOCK_MONOTONIC, &ts);
        if (round == 0) {
            if (n != 3 || strcmp(buf, "hi") != 0 || prio != 0) return fail("queued message: n %ld errno %d", (long)n, errno);
            if (at(before)) return 1;
        } else {
            if (timed_out((long)n, "empty queue")) return 1;
            if (at(before + 2 * NS)) return 1;
        }
    }
    mq_close(q);
    return 0;
}

static int mq_send_case(int kind)
{
    mqd_t q = mq_new(1);
    if (q == (mqd_t)-1) broken("mq_open errno %d", errno);
    clockid_t c = kind == MQ_RT ? CLOCK_REALTIME : CLOCK_MONOTONIC;
    for (int round = 0; round < 2; round++) {
        uint64_t before = mono();
        struct timespec ts = in(c, round == 0 ? 3 * NS : 2 * NS);
        errno = 0;
        int r = kind == MQ_RT ? mq_timedsend(q, "x", 2, 0, &ts)
              : kind == MQ_MONO ? mq_timedsend_monotonic(q, "x", 2, 0, &ts)
              : mq_clocksend(q, "x", 2, 0, CLOCK_MONOTONIC, &ts);
        if (round == 0) { /* room for one message: sends at once */
            if (r != 0) return fail("queue with room: rc %d errno %d", r, errno);
            if (at(before)) return 1;
        } else { /* full: times out at the deadline */
            if (timed_out(r, "full queue")) return 1;
            if (at(before + 2 * NS)) return 1;
        }
    }
    mq_close(q);
    return 0;
}

static int t_mq_timedreceive(void) { return mq_recv_case(MQ_RT); }
static int t_mq_timedreceive_monotonic(void) { return mq_recv_case(MQ_MONO); }
static int t_mq_clockreceive(void) { return mq_recv_case(MQ_CLOCK); }
static int t_mq_timedsend(void) { return mq_send_case(MQ_RT); }
static int t_mq_timedsend_monotonic(void) { return mq_send_case(MQ_MONO); }
static int t_mq_clocksend(void) { return mq_send_case(MQ_CLOCK); }

enum { W_POLL, W_PPOLL, W_SELECT, W_PSELECT };

static volatile sig_atomic_t usr2_seen;
static void on_usr2(int sig)
{
    (void)sig;
    usr2_seen++;
}

/* ppoll and pselect wait under the caller's mask. The thread's own mask
 * blocks SIGUSR2 throughout, and a virtual timer sends SIGUSR2 at +1 s. A
 * caller's mask that lets it through ends the wait with EINTR then, with the
 * handler run during the call (only the caller's mask could admit it). A
 * caller's mask that blocks it leaves the wait to its deadline; the signal is
 * then still pending and unhandled, and is handled once the test unblocks it. */
static int masked_case(int kind, int fd)
{
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_usr2;
    sigemptyset(&sa.sa_mask);
    if (sigaction(SIGUSR2, &sa, NULL) != 0) broken("sigaction errno %d", errno);
    sigset_t usr2;
    sigemptyset(&usr2);
    sigaddset(&usr2, SIGUSR2);
    if (pthread_sigmask(SIG_BLOCK, &usr2, NULL) != 0) broken("sigmask failed");
    struct sigevent ev;
    SIGEV_SIGNAL_INIT(&ev, SIGUSR2);
    timer_t t;
    if (timer_create(CLOCK_MONOTONIC, &ev, &t) != 0) broken("timer_create errno %d", errno);
    for (int admit = 1; admit >= 0; admit--) {
        sigset_t mask;
        sigemptyset(&mask);
        if (!admit) sigaddset(&mask, SIGUSR2);
        usr2_seen = 0;
        uint64_t before = mono();
        struct itimerspec its;
        memset(&its, 0, sizeof its);
        its.it_value.tv_sec = 1;
        if (timer_settime(t, 0, &its, NULL) != 0) broken("timer_settime errno %d", errno);
        struct pollfd f = {.fd = fd, .events = POLLIN, .revents = 0};
        fd_set rd;
        FD_ZERO(&rd);
        FD_SET(fd, &rd);
        struct timespec ts = {.tv_sec = 3, .tv_nsec = 0};
        errno = 0;
        int r = kind == W_PPOLL ? ppoll(&f, 1, &ts, &mask) : pselect(fd + 1, &rd, NULL, NULL, &ts, &mask);
        int e = errno;
        if (admit) {
            if (r != -1 || e != EINTR || usr2_seen != 1)
                return fail("mask admitting the signal: rc %d errno %d handled %d; want EINTR", r, e, (int)usr2_seen);
            if (at(before + NS)) return 1;
        } else {
            sigset_t pending;
            sigemptyset(&pending);
            sigpending(&pending);
            if (r != 0 || usr2_seen != 0 || sigismember(&pending, SIGUSR2) != 1)
                return fail("mask blocking the signal: rc %d errno %d handled %d pending %d; want 0, unhandled, pending",
                            r, e, (int)usr2_seen, sigismember(&pending, SIGUSR2));
            if (at(before + 3 * NS)) return 1;
            pthread_sigmask(SIG_UNBLOCK, &usr2, NULL);
            if (usr2_seen != 1) return fail("the pending signal was not handled once unblocked (%d)", (int)usr2_seen);
        }
    }
    return 0;
}

/* A pipe with one byte in it is readable at once; drained, the wait times out. */
static int fd_case(int kind)
{
    int p[2];
    if (pipe(p) != 0) broken("pipe errno %d", errno);
    if (write(p[1], "x", 1) != 1) broken("write errno %d", errno);
    sigset_t mask;
    sigemptyset(&mask);
    for (int round = 0; round < 2; round++) {
        uint64_t before = mono();
        uint64_t wait = round == 0 ? 3 * NS : 2 * NS;
        struct pollfd f = {.fd = p[0], .events = POLLIN, .revents = 0};
        fd_set rd;
        FD_ZERO(&rd);
        FD_SET(p[0], &rd);
        struct timespec ts = {.tv_sec = (time_t)(wait / NS), .tv_nsec = 0};
        struct timeval tv = {.tv_sec = (time_t)(wait / NS), .tv_usec = 0};
        errno = 0;
        int r = kind == W_POLL ? poll(&f, 1, (int)(wait / 1000000ULL))
              : kind == W_PPOLL ? ppoll(&f, 1, &ts, &mask)
              : kind == W_SELECT ? select(p[0] + 1, &rd, NULL, NULL, &tv)
              : pselect(p[0] + 1, &rd, NULL, NULL, &ts, &mask);
        int ready = kind <= W_PPOLL ? (f.revents & POLLIN) != 0 : FD_ISSET(p[0], &rd) != 0;
        if (round == 0) {
            if (r != 1 || !ready) return fail("readable pipe: rc %d errno %d ready %d", r, errno, ready);
            if (at(before)) return 1;
            char c;
            if (read(p[0], &c, 1) != 1) broken("read errno %d", errno);
        } else {
            if (r != 0 || ready) return fail("empty pipe: rc %d errno %d ready %d; want 0, not ready", r, errno, ready);
            if (at(before + 2 * NS)) return 1;
        }
    }
    if ((kind == W_PPOLL || kind == W_PSELECT) && masked_case(kind, p[0])) return 1;
    close(p[0]);
    close(p[1]);
    return 0;
}

static int t_poll(void) { return fd_case(W_POLL); }
static int t_ppoll(void) { return fd_case(W_PPOLL); }
static int t_select(void) { return fd_case(W_SELECT); }
static int t_pselect(void) { return fd_case(W_PSELECT); }

/* A virtual timer interrupts the wait at +1 s with SIGUSR2; its handler
 * reads the mutex's owner word (a plain atomic load, safe in a handler; QNX
 * keeps 0 there while a mutex is unlocked and the owner's thread id while it
 * is locked), which must say free while the waiter waits. The wait
 * returns 0 then (a signal ends a condvar wait as a spurious wakeup, as in
 * libc), and the next wait times out exactly at its deadline holding the
 * mutex (the unlock at the end must succeed). */
static pthread_mutex_t *probe_mutex;
static volatile sig_atomic_t probe_free = -1;

static void probe(int sig)
{
    (void)sig;
    probe_free = __atomic_load_n(&probe_mutex->__owner, __ATOMIC_SEQ_CST) == 0;
}

static int cond_case(int clockwait)
{
    static pthread_mutex_t m = PTHREAD_MUTEX_INITIALIZER;
    pthread_cond_t c = PTHREAD_COND_INITIALIZER; /* CLOCK_REALTIME */
    probe_mutex = &m;
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = probe;
    sigemptyset(&sa.sa_mask);
    if (sigaction(SIGUSR2, &sa, NULL) != 0) broken("sigaction errno %d", errno);
    struct sigevent ev;
    SIGEV_SIGNAL_INIT(&ev, SIGUSR2);
    timer_t t;
    if (timer_create(CLOCK_MONOTONIC, &ev, &t) != 0) broken("timer_create errno %d", errno);
    if (pthread_mutex_lock(&m) != 0) broken("lock failed");
    if (__atomic_load_n(&m.__owner, __ATOMIC_SEQ_CST) == 0) broken("a locked mutex reads as free");
    uint64_t before = mono();
    struct itimerspec its;
    memset(&its, 0, sizeof its);
    its.it_value.tv_sec = 1;
    if (timer_settime(t, 0, &its, NULL) != 0) broken("timer_settime errno %d", errno);
    clockid_t clk = clockwait ? CLOCK_MONOTONIC : CLOCK_REALTIME;
    struct timespec ts = in(clk, 2 * NS);
    int r = clockwait ? pthread_cond_clockwait(&c, &m, clk, &ts) : pthread_cond_timedwait(&c, &m, &ts);
    if (r != 0) return fail("wait during the timer's signal returned %d; want 0 (spurious wakeup)", r);
    if (at(before + NS)) return 1;
    if (probe_free != 1) return fail("the mutex was not free during the wait (probe %d)", (int)probe_free);
    r = clockwait ? pthread_cond_clockwait(&c, &m, clk, &ts) : pthread_cond_timedwait(&c, &m, &ts);
    if (r != ETIMEDOUT) return fail("second wait returned %d; want ETIMEDOUT", r);
    if (at(before + 2 * NS)) return 1;
    if (!clockwait) { /* a condvar initialized with CLOCK_MONOTONIC waits on that clock */
        pthread_condattr_t a;
        pthread_cond_t cm;
        if (pthread_condattr_init(&a) != 0 || pthread_condattr_setclock(&a, CLOCK_MONOTONIC) != 0 ||
            pthread_cond_init(&cm, &a) != 0)
            broken("monotonic condvar setup failed");
        ts = in(CLOCK_MONOTONIC, NS);
        r = pthread_cond_timedwait(&cm, &m, &ts);
        if (r != ETIMEDOUT) return fail("monotonic condvar returned %d; want ETIMEDOUT", r);
        if (at(before + 3 * NS)) return 1;
    }
    r = pthread_mutex_unlock(&m);
    return r == 0 ? 0 : fail("mutex not held after the wait (unlock %d)", r);
}

static int t_pthread_cond_timedwait(void) { return cond_case(0); }
static int t_pthread_cond_clockwait(void) { return cond_case(1); }

static const struct {
    const char *name;
    int (*fn)(void);
} tests[] = {
    {"clock_gettime", t_clock_gettime}, {"time", t_time}, {"gettimeofday", t_gettimeofday},
    {"ClockTime", t_ClockTime}, {"ClockTime_r", t_ClockTime_r}, {"clock_nanosleep", t_clock_nanosleep},
    {"nanosleep", t_nanosleep}, {"sleep", t_sleep}, {"usleep", t_usleep},
    {"timer_create", t_timer_create}, {"timer_settime", t_timer_settime}, {"timer_gettime", t_timer_gettime},
    {"timer_getoverrun", t_timer_getoverrun}, {"timer_delete", t_timer_delete},
    {"delay", t_delay}, {"TimerTimeout", t_TimerTimeout}, {"TimerTimeout_r", t_TimerTimeout_r},
    {"sem_timedwait", t_sem_timedwait}, {"sem_timedwait_monotonic", t_sem_timedwait_monotonic},
    {"sem_clockwait", t_sem_clockwait}, {"sem_timedwait_np", t_sem_timedwait_np},
    {"mq_timedreceive", t_mq_timedreceive}, {"mq_timedreceive_monotonic", t_mq_timedreceive_monotonic},
    {"mq_clockreceive", t_mq_clockreceive}, {"mq_timedsend", t_mq_timedsend},
    {"mq_timedsend_monotonic", t_mq_timedsend_monotonic}, {"mq_clocksend", t_mq_clocksend},
    {"poll", t_poll}, {"ppoll", t_ppoll}, {"select", t_select}, {"pselect", t_pselect},
    {"pthread_cond_timedwait", t_pthread_cond_timedwait}, {"pthread_cond_clockwait", t_pthread_cond_clockwait},
};

int main(int argc, char **argv)
{
    if (argc != 2) {
        fprintf(stderr, "usage: wraptest <wrapper>\n");
        return 2;
    }
    for (size_t i = 0; i < sizeof tests / sizeof tests[0]; i++) {
        if (strcmp(argv[1], tests[i].name) != 0) continue;
        name = tests[i].name;
        int r = tests[i].fn();
        if (r == 0) printf("PASS %s\n", name);
        return r == 0 ? 0 : 1;
    }
    fprintf(stderr, "wraptest: no test named %s\n", argv[1]);
    return 2;
}
