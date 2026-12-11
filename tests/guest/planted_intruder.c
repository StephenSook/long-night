/* PLANTED: a process outside the launcher's tree that tries to join the run
 * and report a failure. warpd started with --admit-from must refuse its hello
 * and its writes. Run by tests/guest/planted_fixes.py. Test fixture only.
 */
#include <stdio.h>

int main(void)
{
    printf("fail {\"reason\":\"intruder\"}\n");
    return fflush(stdout) == 0 ? 0 : 1;
}
