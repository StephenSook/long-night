/* P10 probe, part 1: does a slog2 line written by a program whose clock reads
 * are interposed (P3 preload with P3_FAKE_OFFSET_S) carry real wall-clock time?
 *
 * Prints the time the program itself sees, writes one slog2f line with a
 * unique tag, and asks the preload which wrappers fired inside slog2f.
 *
 * Usage: p10_slog <tag>
 */
#include <dlfcn.h>
#include <stdio.h>
#include <string.h>
#include <sys/slog2.h>
#include <time.h>

typedef void (*step_fn)(const char *);

int main(int argc, char **argv)
{
    const char *tag = argc > 1 ? argv[1] : "p10";
    step_fn step = (step_fn)dlsym(RTLD_DEFAULT, "p3count_step");
    slog2_buffer_set_config_t cfg;
    slog2_buffer_t buf[1];
    memset(&cfg, 0, sizeof cfg);
    cfg.num_buffers = 1;
    cfg.buffer_set_name = "p10probe";
    cfg.verbosity_level = SLOG2_INFO;
    cfg.buffer_config[0].buffer_name = "main";
    cfg.buffer_config[0].num_pages = 1;
    int r = slog2_register(&cfg, buf, 0);
    printf("slog2_register rc=%d\n", r);
    if (r != 0) return 1;

    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    struct tm tmv;
    gmtime_r(&ts.tv_sec, &tmv);
    char seen[64];
    strftime(seen, sizeof seen, "%Y-%m-%d %H:%M:%S UTC", &tmv);
    printf("program sees CLOCK_REALTIME = %lld (%s)\n", (long long)ts.tv_sec, seen);
    if (step) step("before slog2f");
    r = slog2f(buf[0], 0, SLOG2_INFO, "p10 marker %s program-sees=%lld", tag, (long long)ts.tv_sec);
    if (step) step("slog2f");
    printf("slog2f rc=%d\n", r);
    fflush(stdout);
    return 0;
}
