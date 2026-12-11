/* PLANTED: a descendant of the admitted member tries to join the run.
 *
 * The member spawns warp-run --member 1 around planted_intruder, which says
 * hello and prints a fail line, then waits for it. The child gets a clean
 * environment (no LD_PRELOAD, no WARP_MEMBER), so warp-run itself does not
 * say hello in slot 0 and only planted_intruder asks to join, in slot 1; an
 * inherited slot 0 hint would be refused as taken whatever the admission
 * rule, which is what the first run of this test showed. The child descends from
 * the launched process but is not it. With warpd --admit-only <launcher pid>
 * its hello is refused (it exits WARP_LOST_EXIT) and the run stays
 * NO_FAILURE; under tree admission it joins and its fail line counts. Run by
 * tests/guest/planted_fixes.py. Test fixture only.
 */
#include <spawn.h>
#include <stdio.h>
#include <sys/wait.h>

int main(void)
{
    char *argv[] = {"/tmp/ln/warp-run", "--lib", "/tmp/ln/libwarp.so", "--member", "1", "--events", "--",
                    "/tmp/ln/planted_intruder", NULL};
    char *envp[] = {"PATH=/proc/boot:/usr/bin:/bin", NULL};
    pid_t child;
    int status = 0;
    if (posix_spawn(&child, argv[0], NULL, NULL, argv, envp) != 0) return 1;
    if (waitpid(child, &status, 0) != child) return 1;
    printf("read {\"child_exit\":%d}\n", WIFEXITED(status) ? WEXITSTATUS(status) : -1);
    return fflush(stdout) == 0 ? 0 : 1;
}
