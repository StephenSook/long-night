/* PLANTED surface violation for tools/surface_check.py: sleeps with
 * nanosleep(), a time API outside ventd's covered surface. Test fixture only;
 * it must be rejected. */
#include <time.h>

int main(void)
{
    struct timespec ts = {.tv_sec = 1, .tv_nsec = 0};
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return nanosleep(&ts, NULL);
}
