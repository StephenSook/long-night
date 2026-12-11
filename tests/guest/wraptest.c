/* wraptest: one on-target test per libwarp wrapper.
 *
 * Usage: wraptest <wrapper>   (run as the only member of a fresh warpd)
 * Prints "PASS <wrapper>" and exits 0, or "FAIL <wrapper>: why" and exits 1.
 *
 * A fresh warpd starts at virtual elapsed 0, CLOCK_MONOTONIC = 1 s and
 * CLOCK_REALTIME = 2027-01-01T00:00:00Z, and every wait ends exactly at its
 * virtual deadline, so each test asserts exact values. Run against the mutant
 * library that leaves the wrapper out, the same test must FAIL: the call then
 * reaches libc and real time. tests/guest/coverage.py runs both.
 *
 * Test program only, not for real-world use.
 */
#include <errno.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#define NS 1000000000ULL
#define EPOCH 1798761600ULL /* 2027-01-01T00:00:00Z, warpd's default */
#define MONO0 NS            /* warpd's CLOCK_MONOTONIC base */

static const char *name;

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

static int t_clock_nanosleep(void)
{
    struct timespec rel = {.tv_sec = 2, .tv_nsec = 0};
    if (clock_nanosleep(CLOCK_MONOTONIC, 0, &rel, NULL) != 0) return fail("relative sleep failed");
    if (at(MONO0 + 2 * NS)) return 1;
    struct timespec abs = {.tv_sec = 5, .tv_nsec = 250000000};
    if (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &abs, NULL) != 0) return fail("absolute sleep failed");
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
    return at(MONO0 + 3 * NS);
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
    return 0;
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
    return n == 0 ? 0 : fail("overrun %d (errno %d), expected 0", n, errno);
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
    return at(MONO0 + 6 * NS);
}

static const struct {
    const char *name;
    int (*fn)(void);
} tests[] = {
    {"clock_gettime", t_clock_gettime}, {"time", t_time}, {"gettimeofday", t_gettimeofday},
    {"ClockTime", t_ClockTime}, {"ClockTime_r", t_ClockTime_r}, {"clock_nanosleep", t_clock_nanosleep},
    {"nanosleep", t_nanosleep}, {"sleep", t_sleep}, {"usleep", t_usleep},
    {"timer_create", t_timer_create}, {"timer_settime", t_timer_settime}, {"timer_gettime", t_timer_gettime},
    {"timer_getoverrun", t_timer_getoverrun}, {"timer_delete", t_timer_delete},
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
