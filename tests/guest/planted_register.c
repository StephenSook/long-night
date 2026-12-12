/* PLANTED: a virtual timer whose notification was never registered.
 *
 * One POSIX timer on CLOCK_MONOTONIC raises SIGUSR1 three virtual seconds
 * from now, and the program waits for it in sigwait. With libwarp.so,
 * timer_create registers the sigevent with MsgRegisterEvent on the /dev/warp
 * connection, warpd delivers it at the expiry and the program logs step 2 at
 * virtual second 3. With the planted library
 * (build-qnx/libwarp/planted/libwarp-no-register.so, the same code without
 * that MsgRegisterEvent), the kernel refuses warpd's MsgDeliverEvent, warpd
 * voids the run, and the program never wakes. Run by
 * tests/guest/planted_p5g.py register under warpd --hold --closed-group, so a
 * member left waiting forever is reported as a stall and ended. Test fixture
 * only.
 */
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
    sigaddset(&set, SIGUSR1);
    sigprocmask(SIG_BLOCK, &set, NULL);
    struct sigevent ev;
    SIGEV_SIGNAL_INIT(&ev, SIGUSR1);
    timer_t t;
    if (timer_create(CLOCK_MONOTONIC, &ev, &t) != 0) return 2;
    say("read {\"step\":1}\n");
    struct itimerspec its;
    memset(&its, 0, sizeof its);
    its.it_value.tv_sec = 3;
    if (timer_settime(t, 0, &its, NULL) != 0) return 3;
    int sig = 0;
    if (sigwait(&set, &sig) != 0 || sig != SIGUSR1) return 4;
    say("read {\"step\":2}\n");
    return 0;
}
