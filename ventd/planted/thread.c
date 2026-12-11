/* PLANTED surface violation for tools/surface_check.py: starts a second
 * thread. Test fixture only; it must be rejected. */
#include <pthread.h>
#include <time.h>

static void *run(void *arg)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return arg;
}

int main(void)
{
    pthread_t t;
    if (pthread_create(&t, NULL, run, NULL) != 0) return 1;
    return pthread_join(t, NULL);
}
