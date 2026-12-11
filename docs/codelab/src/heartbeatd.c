#include <stdio.h>
#include <stdlib.h>
#include <sys/slog2.h>
#include <unistd.h>

#define LAB "/tmp/qnx-slm-lab/"

int main(void)
{
    slog2_buffer_set_config_t config = {
        .buffer_set_name = "codelab_heartbeat",
        .num_buffers = 1,
        .verbosity_level = SLOG2_INFO,
        .buffer_config = {{ .buffer_name = "ticks", .num_pages = 1 }},
    };
    slog2_buffer_t log;
    const long pid = (long)getpid();

    if (slog2_register(&config, &log, 0) == -1 ||
        slog2f(log, 0, SLOG2_INFO, "heartbeatd pid=%ld tick=0", pid) == -1) {
        perror("heartbeatd slog2");
        return EXIT_FAILURE;
    }

    FILE *starts = fopen(LAB "starts.log", "a");
    if (!starts) {
        perror("heartbeatd starts.log");
        return EXIT_FAILURE;
    }
    int written = fprintf(starts, "heartbeatd %ld\n", pid);
    if (fclose(starts) == EOF || written < 0) {
        perror("heartbeatd write start");
        return EXIT_FAILURE;
    }

    FILE *ready = fopen(LAB "heartbeat.ready", "w");
    if (!ready || fclose(ready) == EOF) {
        perror("heartbeatd heartbeat.ready");
        return EXIT_FAILURE;
    }

    for (unsigned long tick = 1; ; ++tick) {
        sleep(1);
        if (slog2f(log, 0, SLOG2_INFO, "heartbeatd pid=%ld tick=%lu", pid, tick) == -1) {
            perror("heartbeatd slog2");
            return EXIT_FAILURE;
        }
    }
}
