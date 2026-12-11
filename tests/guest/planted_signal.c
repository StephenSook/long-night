/* PLANTED: a virtual timer signals a thread that is parked in a long sleep.
 *
 * A one-shot virtual timer raises SIGUSR1 one hour in; the only thread is
 * parked in a one-day clock_nanosleep. The sleep must end at the hour with
 * EINTR and 23 hours left, and the handler must run at the hour. If warpd
 * released the day-long park before taking the unblock request, the sleep
 * would end at the day instead. Run by tests/guest/planted_fixes.py.
 * Test fixture only.
 */
#include <errno.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define NS 1000000000ULL

static volatile uint64_t handler_ns;

static uint64_t mono(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * NS + (uint64_t)ts.tv_nsec;
}

static void on_usr1(int sig)
{
    (void)sig;
    handler_ns = mono();
}

int main(void)
{
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_usr1;
    sigaction(SIGUSR1, &sa, NULL);
    struct sigevent ev;
    SIGEV_SIGNAL_INIT(&ev, SIGUSR1);
    timer_t t;
    if (timer_create(CLOCK_MONOTONIC, &ev, &t) != 0) return 1;
    struct itimerspec its;
    memset(&its, 0, sizeof its);
    its.it_value.tv_sec = 3600;
    if (timer_settime(t, 0, &its, NULL) != 0) return 1;
    uint64_t start = mono();
    struct timespec day = {.tv_sec = 86400, .tv_nsec = 0}, left = {0, 0};
    int rc = clock_nanosleep(CLOCK_MONOTONIC, 0, &day, &left);
    uint64_t end = mono();
    printf("read {\"rc\":%d,\"handler_after_ns\":%llu,\"woke_after_ns\":%llu,\"left_ns\":%llu}\n", rc,
           (unsigned long long)(handler_ns ? handler_ns - start : 0), (unsigned long long)(end - start),
           (unsigned long long)((uint64_t)left.tv_sec * NS + (uint64_t)left.tv_nsec));
    return 0;
}
