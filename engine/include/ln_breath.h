/* The breath page: one sample of ventd's breath waveform in shared memory.
 *
 * ventd --breath-shm NAME creates NAME afresh (shm_unlink, then shm_open with
 * O_EXCL and mode 0600) and, after every wake,
 * writes its sample count, its own elapsed application-clock milliseconds and
 * the breath waveform at that instant. Memory writes only: no system call per
 * sample and no log line. lnbridge maps the page read-only and samples it.
 *
 * gen is a sequence lock: odd while ventd writes, even when the page is
 * stable. token is fixed for one writer's lifetime and differs between
 * lifetimes. A reader copies the fields between two reads of the same even
 * gen and the same token; a new token, or a pid that is not the twin's,
 * means a new writer, and the reader maps the name again.
 */
#ifndef LN_BREATH_PAGE_H
#define LN_BREATH_PAGE_H

#include <stdint.h>

#define LN_BREATH_MAGIC 0x52424e4cu /* "LNBR" read as little-endian bytes */
#define LN_BREATH_VERSION 2u
#define LN_BREATH_CYCLE_MS 3700u    /* one breath every 3.7 s of the program's own clock */

struct ln_breath_page {
    uint32_t magic;
    uint32_t version;
    uint64_t token;     /* one writer lifetime: 8 random bytes from /dev/urandom */
    uint64_t gen;
    uint64_t seq;       /* samples written by this process, from 0 */
    uint64_t app_ms;    /* ventd's own elapsed clock, ms since it started */
    uint32_t value_ppm; /* breath waveform, 0 to 1,000,000 */
    uint32_t pid;       /* the writer */
};

#endif
