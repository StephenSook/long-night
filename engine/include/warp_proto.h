/* warp_proto.h: the message protocol between libwarp.so (C) and warpd (C++).
 *
 * A member program reaches /dev/warp through ordinary file descriptors.
 * Every request is a devctl() with one of the DCMD_WARP_* codes below; the
 * data travels in both directions in one fixed-size union, so each code is a
 * __DIOTF (to and from the server).
 *
 * Virtual time is kept as "elapsed" nanoseconds since the run started.
 * CLOCK_MONOTONIC reads mono_base_ns + elapsed, CLOCK_REALTIME reads
 * real_base_ns + elapsed. Both bases are fixed for a run, so every value a
 * member sees is a function of elapsed time only.
 *
 * Development and test tool, prototype, not for real-world use.
 */
#ifndef WARP_PROTO_H
#define WARP_PROTO_H

#include <devctl.h>
#include <stdint.h>
#include <sys/mman.h>
#include <signal.h>

#define WARP_PATH "/dev/warp"
#define WARP_PROTO_VERSION 1u
#define WARP_PAGE_MAGIC 0x5057524c4e47544eULL /* "NTGNLRWP" */

/* Exit status of a member that lost /dev/warp. It never falls back to real time. */
#define WARP_LOST_EXIT 86

/* Shared clock page. warpd maps it read-write; each member gets a
 * read-only mapping through shm_create_handle(..., O_RDONLY, ...).
 * warpd changes it only while every member thread is blocked, and brackets
 * each change with an odd/even sequence count. */
struct warp_page {
    uint64_t magic;
    uint32_t version;
    uint32_t alive; /* 1 while warpd runs; 0 after it shuts down */
    volatile uint64_t seq;
    volatile uint64_t elapsed_ns;
    uint64_t mono_base_ns;
    uint64_t real_base_ns;
};

enum warp_kind {
    WARP_HELLO = 1,     /* join the group; get the clock page handle */
    WARP_PARK = 2,      /* block until elapsed >= deadline */
    WARP_TIMER_NEW = 3, /* create a virtual timer that delivers a registered event */
    WARP_TIMER_SET = 4, /* arm or disarm it */
    WARP_TIMER_GET = 5, /* time left and interval */
    WARP_TIMER_DEL = 6,
    WARP_SWAP = 7, /* from outside the group: the build the aged copy's next start runs */
    WARP_BYE = 15,      /* the process is exiting: warpd stops holding it (no data) */
};

struct warp_hello {
    uint32_t version; /* in: WARP_PROTO_VERSION; out: server's */
    uint32_t member;  /* out: logical member slot */
    int32_t slot_hint; /* in: requested member slot or -1 */
    uint32_t pad;
    shm_handle_t page; /* out */
};

struct warp_park {
    uint64_t deadline_ns; /* in: absolute elapsed time to wake at */
    uint64_t now_ns;      /* out: elapsed time when released */
};

struct warp_timer {
    int32_t id;      /* in for SET/GET/DEL, out for NEW */
    int32_t flags;   /* NEW in: WARP_TIMER_TO_THREAD or 0; GET in: WARP_TIMER_TAKE_OVERRUN or 0; SET in: 0 */
    uint64_t value_ns;    /* SET in: absolute elapsed expiry, 0 disarms; GET out: time left */
    uint64_t interval_ns; /* SET in, GET out */
    uint64_t old_value_ns;    /* SET out: time left before the change */
    uint64_t old_interval_ns; /* SET out */
    uint32_t overrun;         /* GET out */
    int32_t signo;            /* NEW in: the signal the event raises, 0 if none (a registered event hides it) */
    struct sigevent event; /* NEW in: already passed through MsgRegisterEvent */
};

/* warpctl swap-fixed sends this. warpd refuses it from a member of the aged
 * group and from any caller that is not root; it never touches the running
 * member. It records the choice in its --next-build file, and the bench's
 * start script reads that file when it launches the next aged run. */
struct warp_swap {
    char build[16];  /* in: "fixed" or "faulty", NUL-terminated */
    uint64_t now_ns; /* out: elapsed time when warpd recorded the request */
};

union warp_msg {
    struct warp_hello hello;
    struct warp_park park;
    struct warp_timer timer;
    struct warp_swap swap;
};

#define DCMD_WARP_HELLO __DIOTF(_DCMD_MISC, 0x50 + WARP_HELLO, union warp_msg)
#define DCMD_WARP_PARK __DIOTF(_DCMD_MISC, 0x50 + WARP_PARK, union warp_msg)
#define DCMD_WARP_TIMER_NEW __DIOTF(_DCMD_MISC, 0x50 + WARP_TIMER_NEW, union warp_msg)
#define DCMD_WARP_TIMER_SET __DIOTF(_DCMD_MISC, 0x50 + WARP_TIMER_SET, union warp_msg)
#define DCMD_WARP_TIMER_GET __DIOTF(_DCMD_MISC, 0x50 + WARP_TIMER_GET, union warp_msg)
#define DCMD_WARP_TIMER_DEL __DIOTF(_DCMD_MISC, 0x50 + WARP_TIMER_DEL, union warp_msg)
#define DCMD_WARP_SWAP __DIOTF(_DCMD_MISC, 0x50 + WARP_SWAP, union warp_msg)
#define DCMD_WARP_BYE __DIOTF(_DCMD_MISC, 0x50 + WARP_BYE, union warp_msg)

/* WARP_TIMER_GET: set the overrun count to 0 once read, as the kernel does for timer_getoverrun. */
#define WARP_TIMER_TAKE_OVERRUN 1
/* WARP_TIMER_NEW: the event is SIGEV_SIGNAL_THREAD, so its signal is pending on a thread. */
#define WARP_TIMER_TO_THREAD 2

/* Virtual timer ids live above this bit so they never collide with kernel timer ids. */
#define WARP_TIMER_ID_BASE 0x40000000

#endif
