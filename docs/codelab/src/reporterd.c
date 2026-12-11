#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

int main(void)
{
    FILE *starts = fopen("/tmp/qnx-slm-lab/starts.log", "a");
    if (!starts) {
        perror("reporterd starts.log");
        return EXIT_FAILURE;
    }

    int written = fprintf(starts, "reporterd %ld\n", (long)getpid());
    if (fclose(starts) == EOF || written < 0) {
        perror("reporterd write start");
        return EXIT_FAILURE;
    }

    for (;;) {
        pause();
    }
}
