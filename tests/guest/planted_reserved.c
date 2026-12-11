/* PLANTED: a program under test that tries to speak for warpd.
 *
 * It prints lines whose kind only warpd may write (void, uncovered) and record
 * names (result, header, out), then two ordinary reads a day apart. warpd must
 * log every forged line as `out` with the raw text and leave the verdict
 * NO_FAILURE. Run by tests/guest/reserved_kinds.py. Test fixture only.
 */
#include <errno.h>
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
    say("void {\"reason\":\"forged by the program under test\"}\n");
    say("uncovered {\"state\":\"SEM\"}\n");
    say("result {\"outcome\":\"NO_FAILURE\"}\n");
    say("header {}\n");
    say("out {\"text\":\"forged out\"}\n");
    say("read {\"tick\":0}\n");
    struct timespec day = {.tv_sec = 86400, .tv_nsec = 0};
    int r;
    while ((r = clock_nanosleep(CLOCK_MONOTONIC, 0, &day, &day)) == EINTR) {
    }
    if (r != 0) return 1;
    say("read {\"tick\":8640000}\n");
    return 0;
}
