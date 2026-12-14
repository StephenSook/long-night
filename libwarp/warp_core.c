/* warp_core.c: libwarp's connection to warpd.
 *
 * At load time (constructor) the library opens /dev/warp, says hello and maps
 * the clock page read-only. If any step fails the process prints WARP LOST and
 * exits with WARP_LOST_EXIT: a member never runs on real time by accident.
 *
 * Development and test tool, prototype, not for real-world use.
 */
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#include "warp_internal.h"

static int conn = -1;
static const struct warp_page *page;

void warp_lost(const char *why, int err)
{
    char msg[200];
    int n = snprintf(msg, sizeof msg, "WARP LOST: %s: %s\n", why, strerror(err));
    if (n > 0) (void)write(STDERR_FILENO, msg, (size_t)n < sizeof msg ? (size_t)n : sizeof msg - 1);
    _exit(WARP_LOST_EXIT);
}

int warp_fd(void) { return conn; }

int warp_virtual_clock(clockid_t id)
{
    return id == CLOCK_REALTIME || id == CLOCK_MONOTONIC || id == CLOCK_SOFTTIME;
}

uint64_t warp_clock_base(clockid_t id)
{
    return id == CLOCK_MONOTONIC ? page->mono_base_ns : page->real_base_ns;
}

uint64_t warp_elapsed(void)
{
    for (;;) {
        uint64_t s1 = page->seq;
        atomic_thread_fence(memory_order_acquire);
        uint64_t e = page->elapsed_ns;
        atomic_thread_fence(memory_order_acquire);
        uint64_t s2 = page->seq;
        if (s1 == s2 && (s1 & 1) == 0) {
            if (!page->alive) warp_lost("warpd has shut down", ESRCH);
            return e;
        }
    }
}

int warp_park(uint64_t deadline)
{
    union warp_msg m;
    memset(&m, 0, sizeof m);
    m.park.deadline_ns = deadline;
    int r = devctl(conn, DCMD_WARP_PARK, &m, sizeof m, NULL);
    if (r == EOK) return 0;
    if (r == EINTR) return EINTR;
    warp_lost("park on " WARP_PATH " failed", r);
}

int warp_deadline(clockid_t id, int absolute, const struct timespec *ts, uint64_t *out)
{
    if (ts->tv_nsec < 0 || ts->tv_nsec >= (long)NS_PER_S) return EINVAL;
    if (ts->tv_sec < 0) {
        if (!absolute) return EINVAL;
        *out = 0;
        return 0;
    }
    unsigned __int128 v = (unsigned __int128)(uint64_t)ts->tv_sec * NS_PER_S + (uint64_t)ts->tv_nsec;
    if (absolute) {
        uint64_t base = warp_clock_base(id);
        v = v > base ? v - base : 0;
    } else {
        v += warp_elapsed();
    }
    *out = v > UINT64_MAX ? UINT64_MAX : (uint64_t)v;
    return 0;
}

static void hello(void)
{
    conn = open(WARP_PATH, O_RDWR | O_CLOEXEC);
    if (conn < 0) warp_lost("cannot open " WARP_PATH, errno);
    union warp_msg m;
    memset(&m, 0, sizeof m);
    m.hello.version = WARP_PROTO_VERSION;
    m.hello.slot_hint = -1;
    const char *hint = getenv("WARP_MEMBER");
    if (hint != NULL && *hint != '\0') m.hello.slot_hint = atoi(hint);
    int r = devctl(conn, DCMD_WARP_HELLO, &m, sizeof m, NULL);
    if (r != EOK) warp_lost("hello to " WARP_PATH " refused", r);
    if (page != NULL) return; /* a forked child keeps the inherited read-only mapping */
    int pfd = shm_open_handle(m.hello.page, O_RDONLY);
    if (pfd < 0) warp_lost("cannot open the clock page handle", errno);
    void *p = mmap(NULL, sizeof(struct warp_page), PROT_READ, MAP_SHARED, pfd, 0);
    if (p == MAP_FAILED) warp_lost("cannot map the clock page", errno);
    close(pfd);
    page = p;
    if (page->magic != WARP_PAGE_MAGIC || page->version != WARP_PROTO_VERSION)
        warp_lost("clock page has the wrong format", EPROTO);
}

static void after_fork_child(void)
{
    /* The inherited descriptor shares the parent's open control block, so the
     * child opens its own connection and joins as a new member. */
    if (conn >= 0) close(conn);
    conn = -1;
    warp_timers_after_fork();
    hello();
}

/* At exit, tell warpd this process is leaving, before the kernel starts to
 * tear it down: warpd must not stop a process that is exiting (engine/warpd,
 * hold_member). Registered from the constructor, so it runs after the
 * program's own atexit handlers. The process stays a member until its
 * connections close, so lines it still writes are logged. */
static void warp_bye(void)
{
    if (conn < 0) return;
    union warp_msg m;
    memset(&m, 0, sizeof m);
    (void)devctl(conn, DCMD_WARP_BYE, &m, sizeof m, NULL); /* nothing to do if warpd is gone */
}

__attribute__((constructor)) static void warp_init(void)
{
    hello();
    if (pthread_atfork(NULL, NULL, after_fork_child) != 0) warp_lost("pthread_atfork", errno);
    if (atexit(warp_bye) != 0) warp_lost("atexit", ENOMEM);
}
