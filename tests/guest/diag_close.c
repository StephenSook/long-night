/* DIAGNOSTIC: a member that opens and closes connections many times while it
 * runs, then sleeps one virtual second and exits. With 0 rounds it exits at
 * once, printing nothing: the short-lived member of the exit test.
 *
 * Used by tests/guest/planted_mp.py exitvoid, where many short-lived members
 * exit while another member parks, and by the diagnosis of the VOID
 * development runs (docs/lanes/ln-q1.md): a close the program makes while it
 * runs is an ordinary message, while the QNX kernel closes an exiting
 * process's connections with a kernel timeout. Test fixture only.
 */
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    long rounds = argc > 1 ? atol(argv[1]) : 3000;
    if (rounds == 0) return 0;
    for (long i = 0; i < rounds; i++) {
        int a = open("/dev/null", O_RDONLY);
        int b = open("/dev/warp", O_RDONLY);
        if (a < 0 || b < 0) return 1;
        if (close(a) != 0 || close(b) != 0) return 1;
    }
    printf("read {\"closes\":%ld}\n", rounds * 2);
    fflush(stdout);
    struct timespec one = {1, 0};
    if (nanosleep(&one, NULL) != 0) return 1;
    printf("read {\"slept\":true}\n");
    return fflush(stdout) == 0 ? 0 : 1;
}
