/* PLANTED: the dlsym(RTLD_NEXT) bypass, as a library.
 *
 * tests/guest/planted_bypass links this library, so it loads after the
 * preloaded libwarp.so and before libc. dlsym(RTLD_NEXT, "clock_nanosleep")
 * from here is the lookup libwarp itself makes to reach libc's own call, so
 * it skips libwarp's wrapper. Test fixture only.
 */
#include <dlfcn.h>

__attribute__((visibility("default"))) void *planted_next_clock_nanosleep(void)
{
    return dlsym(RTLD_NEXT, "clock_nanosleep");
}
