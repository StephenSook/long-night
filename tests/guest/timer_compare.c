/* timer_compare: the same timer calls on the QNX kernel and under libwarp.
 *
 * Usage: timer_compare <unit in ms>
 * Prints one line per case with counts only, never a duration, then "complete".
 * Run once with no preload (the kernel's own timers, real time) and once as a
 * member of a fresh warpd (virtual time), the two outputs must be the same,
 * line for line. Any call that fails prints ERROR and exits 2.
 *
 *        timer_compare shared
 * Only as a member: a case libwarp cannot give the kernel's answer for. A timer
 * raises a blocked signal that kill() raised first. The kernel keeps both, and
 * warpd must void the run. tests/guest/timer_compare.sh runs all three.
 *
 * Test program only, not for real-world use.
 */
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define NS 1000000000LL
#define HELD 1024 /* as many as libwarp keeps at a time */
#define TIMERS 3000 /* far more than the kernel lets one process register at a time */

static long long unit;
static int chid, coid;
static sigset_t usr1;

__attribute__((format(printf, 1, 2), noreturn)) static void broken(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    printf("ERROR ");
    vprintf(fmt, ap);
    printf("\n");
    va_end(ap);
    exit(2);
}

static void ok(int rc, const char *what)
{
    if (rc != 0) broken("%s: errno %d", what, errno);
}

static long long now(void)
{
    struct timespec ts;
    ok(clock_gettime(CLOCK_MONOTONIC, &ts), "clock_gettime");
    return ts.tv_sec * NS + ts.tv_nsec;
}

static struct timespec ts(long long ns)
{
    struct timespec t = {.tv_sec = (time_t)(ns / NS), .tv_nsec = (long)(ns % NS)};
    return t;
}

/* Sleep to `half` half-units after t0: always between two expirations. */
static void until(long long t0, int half)
{
    struct timespec t = ts(t0 + half * unit / 2);
    int r;
    while ((r = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &t, NULL)) == EINTR) {
    }
    if (r != 0) broken("clock_nanosleep: %d", r);
}

static void on_signal(int sig, siginfo_t *info, void *context)
{
    (void)sig;
    (void)info;
    (void)context;
}

/* How the program handles SIGUSR1: the kernel queues it only with SA_SIGINFO. */
static void handle(int siginfo)
{
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    if (siginfo) {
        sa.sa_sigaction = on_signal;
        sa.sa_flags = SA_SIGINFO;
    } else {
        sa.sa_handler = SIG_DFL;
    }
    ok(sigaction(SIGUSR1, &sa, NULL), "sigaction");
}

enum { SIGNAL, SIGNAL_CODE, SIGNAL_THREAD, PULSE };
static const char *const event_name[] = {"SIGEV_SIGNAL", "SIGEV_SIGNAL_CODE", "SIGEV_SIGNAL_THREAD", "SIGEV_PULSE"};

static timer_t make(int how)
{
    struct sigevent ev;
    memset(&ev, 0, sizeof ev);
    if (how == SIGNAL) SIGEV_SIGNAL_INIT(&ev, SIGUSR1);
    else if (how == SIGNAL_CODE) SIGEV_SIGNAL_CODE_INIT(&ev, SIGUSR1, 0, SI_MINAVAIL);
    else if (how == SIGNAL_THREAD) SIGEV_SIGNAL_THREAD_INIT(&ev, SIGUSR1, 0, SI_MINAVAIL);
    else SIGEV_PULSE_INIT(&ev, coid, 10, 5, 0);
    timer_t t;
    ok(timer_create(CLOCK_MONOTONIC, &ev, &t), "timer_create");
    return t;
}

static long long arm(timer_t t, long long first, long long every)
{
    struct itimerspec its = {.it_value = ts(first), .it_interval = ts(every)};
    long long t0 = now();
    ok(timer_settime(t, 0, &its, NULL), "timer_settime");
    return t0;
}

static int overruns(timer_t t)
{
    int n = timer_getoverrun(t);
    if (n < 0) broken("timer_getoverrun: errno %d", errno);
    return n;
}

static int wait_signal(void)
{
    int sig, r = sigwait(&usr1, &sig);
    if (r != 0) broken("sigwait: %d", r);
    return sig;
}

/* How many signals (or pulses) can be taken now without waiting. */
static int take_all(int how)
{
    int n = 0;
    for (;;) {
        if (how == PULSE) {
            struct _pulse p;
            TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_RECEIVE, NULL, NULL, NULL); /* at once */
            if (MsgReceivePulse(chid, &p, sizeof p, NULL) != 0) {
                if (errno != ETIMEDOUT) broken("MsgReceivePulse: errno %d", errno);
                return n;
            }
        } else {
            sigset_t pending;
            ok(sigpending(&pending), "sigpending");
            if (!sigismember(&pending, SIGUSR1)) return n;
            wait_signal();
        }
        n++;
    }
}

static void drop(timer_t t, int how)
{
    ok(timer_delete(t), "timer_delete");
    take_all(how);
}

static void blocked(int how, int siginfo, int expirations)
{
    if (how != PULSE) handle(siginfo);
    timer_t t = make(how);
    until(arm(t, unit, unit), 2 * expirations + 1);
    int taken = take_all(how);
    int overrun = overruns(t);
    int again = overruns(t);
    printf("%s%s held for %d expirations: taken %d, overrun %d, read again %d\n", event_name[how],
           how == PULSE ? "" : siginfo ? " with SA_SIGINFO" : " with no handler", expirations, taken, overrun, again);
    drop(t, how);
    handle(0);
}

/* An absolute periodic timer armed after its first deadline has passed. */
static void overdue(int quarters)
{
    timer_t t = make(SIGNAL);
    long long t0 = now();
    struct itimerspec its = {.it_value = ts(t0 - quarters * unit / 4), .it_interval = ts(unit)};
    ok(timer_settime(t, TIMER_ABSTIME, &its, NULL), "timer_settime");
    printf("first deadline %d quarters of an interval ago: fires at", quarters);
    for (int i = 0; i < 4; i++) {
        wait_signal();
        printf(" %lld", (now() - t0 + unit / 2) / unit);
    }
    printf(" intervals after arming, overrun %d\n", overruns(t));
    drop(t, SIGNAL);
}

/* A forked child starts with no timers, however many its parent holds. */
static void forked(void)
{
    static timer_t held[HELD];
    struct sigevent none;
    SIGEV_NONE_INIT(&none);
    for (int i = 0; i < HELD; i++) ok(timer_create(CLOCK_MONOTONIC, &none, &held[i]), "timer_create");
    unsetenv("WARP_MEMBER"); /* the child joins warpd as a member of its own */
    fflush(stdout);
    pid_t child = fork();
    if (child == -1) broken("fork: errno %d", errno);
    if (child == 0) {
        timer_t own;
        _exit(timer_create(CLOCK_MONOTONIC, &none, &own) == 0 ? 0 : 1);
    }
    int st;
    if (waitpid(child, &st, 0) != child || !WIFEXITED(st)) broken("the child did not exit by itself: status %d", st);
    printf("parent holds %d timers, forked child makes one: %s\n", HELD, WEXITSTATUS(st) == 0 ? "yes" : "no");
    for (int i = 0; i < HELD; i++) ok(timer_delete(held[i]), "timer_delete");
}

int main(int argc, char **argv)
{
    sigemptyset(&usr1);
    sigaddset(&usr1, SIGUSR1);
    pthread_sigmask(SIG_BLOCK, &usr1, NULL);
    if (argc == 2 && strcmp(argv[1], "shared") == 0) {
        unit = NS;
        timer_t t = make(SIGNAL);
        ok(kill(getpid(), SIGUSR1), "kill");
        until(arm(t, unit, unit), 3);
        return 0;
    }
    unit = argc == 2 ? atoll(argv[1]) * 1000000LL : 0;
    if (unit <= 0) {
        fprintf(stderr, "usage: timer_compare <unit in ms>|shared\n");
        return 2;
    }
    chid = ChannelCreate(_NTO_CHF_PRIVATE);
    coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    if (chid == -1 || coid == -1) broken("channel: errno %d", errno);

    blocked(SIGNAL, 0, 1);
    for (int siginfo = 0; siginfo < 2; siginfo++)
        for (int how = SIGNAL; how <= SIGNAL_THREAD; how++) blocked(how, siginfo, 5);
    blocked(PULSE, 0, 5);

    /* The count stays until timer_getoverrun reads it: a later signal does not clear it. */
    timer_t t = make(SIGNAL);
    until(arm(t, unit, unit), 11);
    wait_signal();
    wait_signal();
    printf("5 expirations, then one more signal: overrun %d\n", overruns(t));
    drop(t, SIGNAL);

    /* Neither timer_gettime nor timer_settime clears it. */
    struct itimerspec left, off;
    memset(&off, 0, sizeof off);
    t = make(SIGNAL);
    until(arm(t, unit, unit), 7);
    ok(timer_gettime(t, &left), "timer_gettime");
    ok(timer_settime(t, 0, &off, NULL), "timer_settime");
    int overrun = overruns(t);
    printf("3 expirations, read, disarmed: overrun %d, taken %d\n", overrun, take_all(SIGNAL));
    drop(t, SIGNAL);

    overdue(2);
    overdue(7);
    overdue(14);

    for (int i = 0; i < TIMERS; i++) ok(timer_delete(make(SIGNAL)), "timer_delete");
    printf("created and deleted %d timers\n", TIMERS);

    forked();

    /* 2^64 ns: a deadline that does not fit 64 bits is far away, never "disarm". */
    struct itimerspec far = {.it_value = {.tv_sec = 18446744073LL, .tv_nsec = 709551616L}};
    memset(&left, 0, sizeof left);
    t = make(SIGNAL);
    ok(timer_settime(t, 0, &far, NULL), "timer_settime for 2^64 ns");
    ok(timer_gettime(t, &left), "timer_gettime");
    printf("armed for 2^64 ns: armed %s\n", left.it_value.tv_sec != 0 || left.it_value.tv_nsec != 0 ? "yes" : "no");
    drop(t, SIGNAL);
    printf("complete\n");
    return 0;
}
