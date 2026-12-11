/* PLANTED: the admitted member for the enrollment test.
 *
 * Blocks SIGUSR1, creates the file named by argv[1] to say it is ready, logs
 * one read, and waits (untimed) for SIGUSR1 from the test script, which first
 * runs an intruder outside the launcher's process tree. Run by
 * tests/guest/planted_fixes.py. Test fixture only.
 */
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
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
    printf("read {\"step\":2}\n");
    unlink(argv[1]);
    return 0;
}
