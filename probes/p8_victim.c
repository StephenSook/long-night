/* P8 probe: a trivial long-running component for a private slm instance to
 * launch, so the probe can kill it and watch slm restart it.
 * Prints its pid and start time to a file named by argv[1], then sleeps.
 */
#include <stdio.h>
#include <time.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    if (argc > 1) {
        FILE *f = fopen(argv[1], "a");
        if (f) {
            fprintf(f, "started pid=%d at=%lld\n", (int)getpid(), (long long)time(NULL));
            fclose(f);
        }
    }
    for (;;) sleep(60);
}
