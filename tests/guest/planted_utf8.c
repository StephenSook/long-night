/* PLANTED: event text that differs only in how a character is written.
 *
 * Line 1 carries a literal UTF-8 e-acute; line 2 carries the two escaped code
 * points U+00C3 U+00A9, whose single bytes spell that same UTF-8 sequence;
 * line 3 carries a byte that is not valid UTF-8. The logged details must all
 * differ. Run by tests/guest/planted_fixes.py. Test fixture only.
 */
#include <stdio.h>

int main(void)
{
    printf("read {\"t\":\"\xc3\xa9\"}\n");
    printf("read {\"t\":\"\\u00c3\\u00a9\"}\n");
    printf("read {\"t\":\"\xff\"}\n");
    return fflush(stdout) == 0 ? 0 : 1;
}
