/* ln_slog.h: our own engine events in slog2, the QNX system logger.
 *
 * warpd and lnwatch each register one buffer set under their own name, so
 * `slog2info -b warpd` and `slog2info -b lnwatch` show only our events. A line
 * says what happened in plain words: a state change, a virtual day, a member
 * slot or a pid. No line carries a real duration, a rate or a count of polls,
 * and nothing here measures QNX itself (licence 4.6(i)). slog2info prints its
 * own timestamp in front of each line; the bench keeps those private and
 * commits the message text only (tests/guest/bench.py).
 *
 * If registration fails the program keeps running and logs nothing: slog2 is
 * a view of the engine, never part of its result.
 *
 * Prototype, not for real-world use.
 */
#ifndef LN_SLOG_H
#define LN_SLOG_H

#include <stdarg.h>
#include <string.h>
#include <sys/slog2.h>

static slog2_buffer_t ln_slog_buffer;
static int ln_slog_ready;

/* Registers buffer set `name` with one 4 KiB page. Returns 0 or -1. */
static inline int ln_slog_open(const char *name)
{
    slog2_buffer_set_config_t cfg;
    memset(&cfg, 0, sizeof cfg);
    cfg.num_buffers = 1;
    cfg.buffer_set_name = name;
    cfg.verbosity_level = SLOG2_INFO;
    cfg.buffer_config[0].buffer_name = "events";
    cfg.buffer_config[0].num_pages = 1;
    ln_slog_ready = slog2_register(&cfg, &ln_slog_buffer, 0) == 0;
    return ln_slog_ready ? 0 : -1;
}

__attribute__((format(printf, 1, 2))) static inline void ln_slog(const char *fmt, ...)
{
    if (!ln_slog_ready) return;
    va_list ap;
    va_start(ap, fmt);
    vslog2f(ln_slog_buffer, 0, SLOG2_INFO, fmt, ap);
    va_end(ap);
}

#endif
