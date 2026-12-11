/* PLANTED: a worker that wakes the first thread and exits.
 *
 * The first thread blocks SIGUSR1, starts a worker and waits in sigwaitinfo.
 * The worker sends SIGUSR1 to the first thread and returns; nobody joins it,
 * so it stays an exited thread. The first thread then sleeps one virtual hour
 * through libwarp, and warpd's scans see the exited worker. A worker like
 * this, timed to exit while a scan runs, is how a second thread could wake
 * the first after the scan read it as blocked (review round 3, finding 3).
 *
 * If pthread_create fails (warp-run --one-thread sets the thread limit to 1)
 * the program logs the error and exits 7. Run by tests/guest/planted_fixes.py.
 * Test fixture only.
 */
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

static pthread_t first;

static void *worker(void *arg)
{
    (void)arg;
    pthread_kill(first, SIGUSR1);
    return NULL;
}

int main(void)
{
    sigset_t set;
    sigemptyset(&set);
    sigaddset(&set, SIGUSR1);
    if (pthread_sigmask(SIG_BLOCK, &set, NULL) != 0) return 1;
    first = pthread_self();
    pthread_t t;
    int e = pthread_create(&t, NULL, worker, NULL);
    if (e != 0) {
        printf("read {\"pthread_create\":\"%s\"}\n", e == EAGAIN ? "EAGAIN" : strerror(e));
        fflush(stdout);
        return 7;
    }
    siginfo_t info;
    if (sigwaitinfo(&set, &info) != SIGUSR1) return 1;
    printf("read {\"woken_by\":\"worker\"}\n");
    fflush(stdout);
    struct timespec hour = {3600, 0};
    if (nanosleep(&hour, NULL) != 0) return 1;
    printf("read {\"slept\":\"one hour\"}\n");
    return fflush(stdout) == 0 ? 0 : 1;
}
