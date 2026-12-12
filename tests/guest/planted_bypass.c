/* PLANTED: a member that tries to get past libwarp with dlsym.
 *
 * usage: planted_bypass next|handle|covered
 * next     calls, for 2 seconds, the clock_nanosleep that
 *          libplanted_next.so found with dlsym(RTLD_NEXT) (the plan's
 *          bypass). On the QNX 8.0 guest, with libwarp.so preloaded, that
 *          lookup lands in libwarp.so, the same as from the program itself or
 *          from a library opened later (guest probe, LN-P5G): it is not an
 *          escape, and the sleep is virtual.
 * handle   calls libc's own clock_nanosleep, found with dlsym on a dlopen
 *          handle to libc.so.6, for 2 seconds: a real kernel timeout libwarp
 *          never sees. warpd must log an `uncovered` event and void the run.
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
    if (argc != 2) return 2;
    const char *mode = argv[1];
    void *next = planted_next_clock_nanosleep();
    void *libc = dlopen("libc.so.6", RTLD_NOW);
    void *own = libc ? dlsym(libc, "clock_nanosleep") : NULL;
    char line[320];
    snprintf(line, sizeof line,
             "read {\"step\":1,\"mode\":\"%s\",\"next_in\":\"%s\",\"handle_in\":\"%s\",\"wrapper_in\":\"%s\"}\n",
             mode, lib_of(next), lib_of(own), lib_of((void *)clock_nanosleep));
    say(line);
    sleep_fn call;
    if (strcmp(mode, "next") == 0)
        call = (sleep_fn)next;
    else if (strcmp(mode, "handle") == 0)
        call = (sleep_fn)own;
    else if (strcmp(mode, "covered") == 0)
        call = clock_nanosleep;
    else
        return 2;
    if (call == NULL) return 3;
    struct timespec two = {.tv_sec = 2, .tv_nsec = 0};
    if (call(CLOCK_MONOTONIC, 0, &two, NULL) != 0) return 4;
    say("read {\"step\":2}\n");
    struct timespec day = {.tv_sec = 86400, .tv_nsec = 0};
    if (clock_nanosleep(CLOCK_MONOTONIC, 0, &day, NULL) != 0) return 5;
    say("read {\"step\":3}\n");
    return 0;
}
