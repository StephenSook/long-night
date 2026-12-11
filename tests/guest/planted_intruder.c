/* PLANTED: a process other than the launched member that tries to join the
 * run and report a failure (started beside the member by the admit test, and
 * as the member's own child by the spawn test). warpd started with
 * --admit-only must refuse its hello and its writes. Run by
 * tests/guest/planted_fixes.py. Test fixture only.
 */
#include <stdio.h>

int main(void)
{
    printf("fail {\"reason\":\"intruder\"}\n");
    return fflush(stdout) == 0 ? 0 : 1;
}
