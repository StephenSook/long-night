/* PLANTED: the clock server stops while the member waits.
 *
 * The member logs one read, creates the file named by argv[1] to say it is
 * ready, and waits (untimed) for SIGUSR1. The test script reads /dev/warp,
 * stops warpd with SIGTERM, then sends SIGUSR1. The member's next libwarp
 * call (a one-second sleep) must find warpd gone, print WARP LOST and exit
 * with WARP_LOST_EXIT (86); it must never sleep on real time instead. Run
 * by tests/guest/planted_fixes.py. Test fixture only.
 */
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    sigset_t set;
    sigemptyset(&set);
    sigaddset(&set, SIGUSR1);
    sigprocmask(SIG_BLOCK, &set, NULL);
    printf("read {\"step\":1}\n");
    fflush(stdout);
    int fd = open(argv[1], O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) return 1;
    close(fd);
    int sig = 0;
    if (sigwait(&set, &sig) != 0) return 1;
    unlink(argv[1]);
    struct timespec one = {1, 0};
    nanosleep(&one, NULL);
    return 0; /* reached only if the sleep did not find warpd gone */
}
