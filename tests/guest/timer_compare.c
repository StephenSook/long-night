/* timer_compare: the same timer calls on the QNX kernel and under libwarp.
 *
 * Usage: timer_compare <unit in ms>
 * Prints one line per case with counts only, never a duration. Run once with
 * no preload (the kernel's own timers, real time) and once as a member of a
 * fresh warpd (virtual time), the two outputs must be the same, line for line.
 * tests/guest/timer_compare.sh runs both and compares them.
 *
 * Test program only, not for real-world use.
 */
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/neutrino.h>
#include <time.h>
#include <unistd.h>

#define NS 1000000000LL

static long long unit;
static int chid, coid;
static sigset_t usr1;

static long long now(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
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
    while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &t, NULL) == EINTR) {
    }
}

enum { SIGNAL, SIGNAL_THREAD, PULSE };

static timer_t make(int how)
{
    struct sigevent ev;
    memset(&ev, 0, sizeof ev);
    if (how == SIGNAL) SIGEV_SIGNAL_INIT(&ev, SIGUSR1);
    else if (how == SIGNAL_THREAD) SIGEV_SIGNAL_THREAD_INIT(&ev, SIGUSR1, 0, SI_MINAVAIL);
    else SIGEV_PULSE_INIT(&ev, coid, 10, 5, 0);
    timer_t t;
    if (timer_create(CLOCK_MONOTONIC, &ev, &t) != 0) {
        printf("ERROR timer_create errno %d\n", errno);
        exit(2);
    }
    return t;
}

static long long arm(timer_t t, long long first, long long every)
{
    struct itimerspec its = {.it_value = ts(first), .it_interval = ts(every)};
    long long t0 = now();
    if (timer_settime(t, 0, &its, NULL) != 0) {
        printf("ERROR timer_settime errno %d\n", errno);
        exit(2);
    }
    return t0;
}

/* How many signals (or pulses) can be taken now without waiting. */
static int take_all(int how)
{
    int n = 0;
    for (;;) {
        if (how == PULSE) {
            struct _pulse p;
            TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_RECEIVE, NULL, NULL, NULL); /* at once */
            if (MsgReceivePulse(chid, &p, sizeof p, NULL) != 0) return n;
        } else {
            sigset_t pending;
            int sig;
            sigpending(&pending);
            if (!sigismember(&pending, SIGUSR1)) return n;
            sigwait(&usr1, &sig);
        }
        n++;
    }
}

static void blocked(const char *what, int how, int expirations)
{
    timer_t t = make(how);
    until(arm(t, unit, unit), 2 * expirations + 1);
    int taken = take_all(how);
    int overrun = timer_getoverrun(t);
    int again = timer_getoverrun(t);
    printf("%s held for %d expirations: taken %d, overrun %d, read again %d\n", what, expirations, taken, overrun, again);
    timer_delete(t);
    take_all(how);
}

/* An absolute periodic timer armed after its first deadline has passed. */
static void overdue(int quarters)
{
    timer_t t = make(SIGNAL);
    long long t0 = now();
    struct itimerspec its = {.it_value = ts(t0 - quarters * unit / 4), .it_interval = ts(unit)};
    timer_settime(t, TIMER_ABSTIME, &its, NULL);
    printf("first deadline %d quarters of an interval ago: fires at", quarters);
    for (int i = 0; i < 4; i++) {
        int sig;
        sigwait(&usr1, &sig);
        printf(" %lld", (now() - t0 + unit / 2) / unit);
    }
    printf(" intervals after arming, overrun %d\n", timer_getoverrun(t));
    timer_delete(t);
    take_all(SIGNAL);
}

int main(int argc, char **argv)
{
    unit = argc == 2 ? atoll(argv[1]) * 1000000LL : 0;
    if (unit <= 0) {
        fprintf(stderr, "usage: timer_compare <unit in ms>\n");
        return 2;
    }
    chid = ChannelCreate(_NTO_CHF_PRIVATE);
    coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    if (chid == -1 || coid == -1) return 2;
    sigemptyset(&usr1);
    sigaddset(&usr1, SIGUSR1);
    pthread_sigmask(SIG_BLOCK, &usr1, NULL);

    blocked("signal", SIGNAL, 1);
    blocked("signal", SIGNAL, 5);
    blocked("thread signal", SIGNAL_THREAD, 3);
    blocked("pulse", PULSE, 5);

    /* The count stays until timer_getoverrun reads it: a later signal does not clear it. */
    timer_t t = make(SIGNAL);
    int sig;
    until(arm(t, unit, unit), 11);
    sigwait(&usr1, &sig);
    sigwait(&usr1, &sig);
    printf("5 expirations, then one more signal: overrun %d\n", timer_getoverrun(t));
    timer_delete(t);
    take_all(SIGNAL);

    /* Neither timer_gettime nor timer_settime clears it. */
    struct itimerspec left, off;
    memset(&off, 0, sizeof off);
    t = make(SIGNAL);
    until(arm(t, unit, unit), 7);
    timer_gettime(t, &left);
    timer_settime(t, 0, &off, NULL);
    printf("3 expirations, read, disarmed: overrun %d, taken %d\n", timer_getoverrun(t), take_all(SIGNAL));
    timer_delete(t);

    /* A signal someone else raised first is not this timer's: the first expiration is no overrun. */
    t = make(SIGNAL);
    kill(getpid(), SIGUSR1);
    until(arm(t, unit, unit), 7);
    printf("3 expirations behind another signal: overrun %d\n", timer_getoverrun(t));
    timer_delete(t);
    take_all(SIGNAL);

    overdue(2);
    overdue(7);
    overdue(14);

    int made = 0;
    for (; made < 3000; made++) {
        struct sigevent ev;
        SIGEV_SIGNAL_INIT(&ev, SIGUSR1);
        if (timer_create(CLOCK_MONOTONIC, &ev, &t) != 0 || timer_delete(t) != 0) break;
    }
    printf("created and deleted %d of 3000 timers\n", made);

    /* 2^64 ns: a deadline that does not fit 64 bits is far away, never "disarm". */
    struct itimerspec far = {.it_value = {.tv_sec = 18446744073LL, .tv_nsec = 709551616L}};
    t = make(SIGNAL);
    int r = timer_settime(t, 0, &far, NULL);
    timer_gettime(t, &left);
    printf("armed for 2^64 ns: returns %d, armed %s\n", r, left.it_value.tv_sec != 0 || left.it_value.tv_nsec != 0 ? "yes" : "no");
    timer_delete(t);
    return 0;
}
