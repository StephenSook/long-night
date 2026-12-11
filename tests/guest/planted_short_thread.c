/* PLANTED: a second thread that lives only long enough to log one line.
 *
 * The member starts a thread that writes one event line to stdout (the
 * /dev/warp log) from its own thread and exits; the first thread joins it
 * and logs a line of its own. No scan need ever see the second thread
 * alive, so only warpd's check on where a request came from can catch it:
 * the run must be VOID. Run by tests/guest/planted_fixes.py. Test fixture
 * only.
 */
#include <pthread.h>
#include <stdio.h>
#include <unistd.h>

static void *second(void *arg)
{
    (void)arg;
    static const char line[] = "read {\"from\":\"second thread\"}\n";
    if (write(1, line, sizeof line - 1) != (ssize_t)(sizeof line - 1)) return (void *)1;
    return NULL;
}

int main(void)
{
    pthread_t t;
    void *rc = NULL;
    if (pthread_create(&t, NULL, second, NULL) != 0 || pthread_join(t, &rc) != 0 || rc != NULL) return 1;
    printf("read {\"from\":\"first thread\"}\n");
    return fflush(stdout) == 0 ? 0 : 1;
}
