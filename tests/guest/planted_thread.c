/* PLANTED: a member with a second thread.
 *
 * warpd proves quiescence for single-thread members only, so a member that
 * starts a second thread must make the run VOID. The worker waits on a
 * semaphore that main posts after a one-day libwarp sleep. Run by
 * tests/guest/planted_fixes.py. Test fixture only.
 */
#include <pthread.h>
#include <semaphore.h>
#include <stdio.h>
#include <time.h>

static sem_t go;

static void *worker(void *arg)
{
    (void)arg;
    sem_wait(&go);
    return NULL;
}

int main(void)
{
    pthread_t th;
    if (sem_init(&go, 0, 0) != 0 || pthread_create(&th, NULL, worker, NULL) != 0) return 1;
    struct timespec day = {.tv_sec = 86400, .tv_nsec = 0};
    int rc = clock_nanosleep(CLOCK_MONOTONIC, 0, &day, NULL);
    sem_post(&go);
    pthread_join(th, NULL);
    printf("read {\"rc\":%d}\n", rc);
    return 0;
}
