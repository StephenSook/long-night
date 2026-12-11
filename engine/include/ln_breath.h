/* The breath page: one sample of ventd's breath waveform in shared memory.
 *
 * ventd --breath-shm NAME creates NAME with shm_open and, after every wake,
 * writes its sample count, its own elapsed application-clock milliseconds and
 * the breath waveform at that instant. Memory writes only: no system call per
 * sample and no log line. lnbridge maps the page read-only and samples it.
 *
 * gen is a sequence lock: odd while ventd writes, even when the page is
 * stable. A reader copies the fields between two reads of the same even gen.
 */
#ifndef LN_BREATH_PAGE_H
#define LN_BREATH_PAGE_H

#include <stdint.h>

#define LN_BREATH_MAGIC 0x52424e4cu /* "LNBR" read as little-endian bytes */
#define LN_BREATH_VERSION 1u
#define LN_BREATH_CYCLE_MS 3700u    /* one breath every 3.7 s of the program's own clock */

struct ln_breath_page {
    uint32_t magic;
    uint32_t version;
    uint64_t gen;
    uint64_t seq;       /* samples written by this process, from 0 */
    uint64_t app_ms;    /* ventd's own elapsed clock, ms since it started */
    uint32_t value_ppm; /* breath waveform, 0 to 1,000,000 */
    uint32_t pid;       /* the writer */
};

#endif
