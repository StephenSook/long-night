/* PLANTED surface violation for tools/surface_check.py: reads the cycle
 * counter with ClockCycles(), an inline rdtsc that libwarp cannot interpose.
 * Test fixture only; it must be rejected. */
#include <stdio.h>
#include <sys/neutrino.h>
#include <time.h>

int main(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    printf("%llu\n", (unsigned long long)ClockCycles());
    return 0;
}
