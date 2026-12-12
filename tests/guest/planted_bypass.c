/* PLANTED: a member that escapes libwarp through dlsym(RTLD_NEXT).
 *
 * usage: planted_bypass bypass|covered
 * bypass   calls the clock_nanosleep that libplanted_next.so found with
 *          dlsym(RTLD_NEXT) (libc's own) for 2 seconds: a real kernel
 *          timeout libwarp never sees. warpd must log an `uncovered` event
 *          for it and void the run.
 * covered  the same 2-second clock_nanosleep through libwarp's wrapper (the
 *          control): a virtual sleep, no uncovered event.
 * Step 1 records which library each lookup landed in (dladdr), step 2 comes
 * after the 2-second sleep, step 3 after one more virtual day through libwarp.
 * Run by tests/guest/planted_p5g.py bypass. Test fixture only.
 */
#include <dlfcn.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

typedef int (*sleep_fn)(clockid_t, int, const struct timespec *, struct timespec *);

void *planted_next_clock_nanosleep(void);

static const char *lib_of(void *p)
{
    Dl_info info;
    if (p == NULL || dladdr(p, &info) == 0 || info.dli_fname == NULL) return "none";
    const char *slash = strrchr(info.dli_fname, '/');
    return slash ? slash + 1 : info.dli_fname;
}

static void say(const char *line)
{
    size_t n = strlen(line);
    if (write(STDOUT_FILENO, line, n) != (ssize_t)n) _exit(1);
}

int main(int argc, char **argv)
{
    if (argc != 2 || (strcmp(argv[1], "bypass") != 0 && strcmp(argv[1], "covered") != 0)) return 2;
    int bypass = strcmp(argv[1], "bypass") == 0;
    void *next = planted_next_clock_nanosleep();
    char line[256];
    snprintf(line, sizeof line, "read {\"step\":1,\"mode\":\"%s\",\"next_in\":\"%s\",\"wrapper_in\":\"%s\"}\n",
             argv[1], lib_of(next), lib_of((void *)clock_nanosleep));
    say(line);
    if (next == NULL) return 3;
    struct timespec two = {.tv_sec = 2, .tv_nsec = 0};
    int r = bypass ? ((sleep_fn)next)(CLOCK_MONOTONIC, 0, &two, NULL) : clock_nanosleep(CLOCK_MONOTONIC, 0, &two, NULL);
    if (r != 0) return 4;
    say("read {\"step\":2}\n");
    struct timespec day = {.tv_sec = 86400, .tv_nsec = 0};
    if (clock_nanosleep(CLOCK_MONOTONIC, 0, &day, NULL) != 0) return 5;
    say("read {\"step\":3}\n");
    return 0;
}
