/* PLANTED: a timer whose creating thread has exited.
 *
 * A worker thread creates and arms a one-hour SIGUSR1 timer, then exits. Main
 * then sleeps two hours through libwarp. warpd delivers the event through the
 * rcvid saved from the worker's last timer message. The test records whether
 * that delivery still reaches the process (it does on QNX 8.0: the sleep ends
 * at the hour with EINTR). Run with warpd --allow-threads by
 * tests/guest/planted_fixes.py. Test fixture only.
 */
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

static volatile int got;

static void on_usr1(int sig)
{
    (void)sig;
    got = 1;
}

static void *worker(void *arg)
{
    (void)arg;
    struct sigevent ev;
    SIGEV_SIGNAL_INIT(&ev, SIGUSR1);
    timer_t t;
    if (timer_create(CLOCK_MONOTONIC, &ev, &t) != 0) return (void *)1;
    struct itimerspec its;
    memset(&its, 0, sizeof its);
    its.it_value.tv_sec = 3600;
    if (timer_settime(t, 0, &its, NULL) != 0) return (void *)1;
    return NULL;
}

int main(void)
{
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_usr1;
    sigaction(SIGUSR1, &sa, NULL);
    pthread_t th;
    void *res = NULL;
    if (pthread_create(&th, NULL, worker, NULL) != 0 || pthread_join(th, &res) != 0 || res != NULL) return 1;
    struct timespec two = {.tv_sec = 7200, .tv_nsec = 0};
    int rc = clock_nanosleep(CLOCK_MONOTONIC, 0, &two, NULL);
    printf("read {\"rc\":%d,\"signalled\":%d}\n", rc, got);
    return 0;
}
