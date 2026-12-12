/* PLANTED: a member that escapes libwarp with a real kernel timeout.
 *
 * sigtimedwait() arms its timeout through TimerTimeout. libwarp passes a
 * timeout still in the future to the kernel (libwarp/warp_tt.c), so this
 * 2-second wait runs on real time. warpd must notice the thread blocked with
 * a kernel timeout, refuse to advance virtual time past it, and log one
 * `uncovered` event under its own slot. Then it sleeps one virtual day through
 * libwarp to show the run carries on. Run by tests/guest/uncovered.py. Fixture.
 */
#include <errno.h>
#include <signal.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static void say(const char *line)
{
    size_t n = strlen(line);
    if (write(STDOUT_FILENO, line, n) != (ssize_t)n) _exit(1);
}

int main(void)
{
    sigset_t set;
    sigemptyset(&set);
    sigaddset(&set, SIGUSR2);
    sigprocmask(SIG_BLOCK, &set, NULL);
    say("read {\"step\":1}\n");
    struct timespec two = {.tv_sec = 2, .tv_nsec = 0};
    if (sigtimedwait(&set, NULL, &two) != -1 || errno != EAGAIN) return 1;
    say("read {\"step\":2}\n");
    struct timespec day = {.tv_sec = 86400, .tv_nsec = 0};
    if (clock_nanosleep(CLOCK_MONOTONIC, 0, &day, NULL) != 0) return 1;
    say("read {\"step\":3}\n");
    return 0;
}
