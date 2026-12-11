/* ventd: our ventilator-style demo service, with planted defects.
 *
 * PLANTED DEFECTS, for testing only. This is a development test program, not
 * a medical device and not for real-world use.
 *
 * ventd keeps a 10 ms tick count derived from CLOCK_MONOTONIC and wakes on a
 * fixed period with clock_nanosleep(TIMER_ABSTIME). Those two calls are its
 * whole time surface (tools/surface_check.py enforces it). Because the ticks
 * come from the clock, not from counting wakes, the wake period never moves the
 * day a defect shows up; it only sets how often ventd looks.
 *
 *   --defect table  an alarm table with 4,096 slots gains one permanent alarm
 *                   per virtual hour and never frees it: full at hour 4,096.
 *   --defect wrap   the tick count is kept in 32 bits and read as signed: it
 *                   turns negative at tick 2^31 (virtual day 248.551).
 *   --defect none   both fixed: alarms are freed, the count is 64-bit. Runs to
 *                   the horizon (default 3,652 virtual days) and exits 0.
 *
 * Events go to standard output, one per line: `kind {json}`. Under warp-run
 * --events that is /dev/warp, and warpd stamps each line with virtual time.
 * Exit status: 0 horizon reached, 3 failure detected, 1 clock error, 2 usage.
 */
#include <errno.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define NS_PER_S 1000000000ULL
#define TICK_NS 10000000ULL /* 10 ms */
#define HOUR_NS (3600ULL * NS_PER_S)
#define DAY_NS (24ULL * HOUR_NS)
#define TABLE_SLOTS 4096

enum defect { TABLE, WRAP, NONE };

__attribute__((format(printf, 2, 3))) static void emit(const char *kind, const char *fmt, ...)
{
    char detail[120];
    char line[160];
    va_list ap;
    va_start(ap, fmt);
    int d = vsnprintf(detail, sizeof detail, fmt, ap);
    va_end(ap);
    int n = snprintf(line, sizeof line, "%s %s\n", kind, detail);
    if (d <= 0 || (size_t)d >= sizeof detail || n <= 0 || (size_t)n >= sizeof line ||
        write(STDOUT_FILENO, line, (size_t)n) != n)
        _exit(1);
}

static uint64_t mono_ns(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) _exit(1);
    return (uint64_t)ts.tv_sec * NS_PER_S + (uint64_t)ts.tv_nsec;
}

static void sleep_until(uint64_t ns)
{
    struct timespec ts = {.tv_sec = (time_t)(ns / NS_PER_S), .tv_nsec = (long)(ns % NS_PER_S)};
    int r;
    while ((r = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &ts, NULL)) == EINTR) {
    }
    if (r != 0) _exit(1);
}

/* The planted 32-bit counter, read as signed with a defined conversion. */
static long long wrapped_tick(uint64_t ticks)
{
    uint32_t t32 = (uint32_t)ticks;
    return t32 >= 0x80000000u ? (long long)t32 - 0x100000000LL : (long long)t32;
}

static void usage(void)
{
    fprintf(stderr, "usage: ventd --defect table|wrap|none [--period-ms N] [--days N]\n");
    exit(2);
}

int main(int argc, char **argv)
{
    enum defect defect = NONE;
    int have_defect = 0;
    uint64_t period_ms = 10, horizon_days = 3652;
    for (int i = 1; i < argc; i++) {
        if (i + 1 < argc && strcmp(argv[i], "--defect") == 0) {
            const char *d = argv[++i];
            have_defect = 1;
            if (strcmp(d, "table") == 0) defect = TABLE;
            else if (strcmp(d, "wrap") == 0) defect = WRAP;
            else if (strcmp(d, "none") == 0) defect = NONE;
            else usage();
        } else if (i + 1 < argc && strcmp(argv[i], "--period-ms") == 0) {
            period_ms = strtoull(argv[++i], NULL, 10);
        } else if (i + 1 < argc && strcmp(argv[i], "--days") == 0) {
            horizon_days = strtoull(argv[++i], NULL, 10);
        } else {
            usage();
        }
    }
    if (!have_defect || period_ms == 0 || horizon_days == 0) usage();
    const uint64_t period = period_ms * 1000000ULL;

    unsigned used = 0;           /* alarm table slots in use */
    unsigned long long next_id = 1;
    uint64_t hours_done = 0, days_done = 0;
    const uint64_t start = mono_ns();

    if (defect == TABLE) emit("table_used", "{\"used\":0,\"capacity\":%d}", TABLE_SLOTS);
    if (defect == WRAP) emit("read", "{\"tick\":%lld}", 0LL);

    for (uint64_t k = 1;; k++) {
        sleep_until(start + k * period);
        uint64_t elapsed = mono_ns() - start;
        uint64_t ticks = elapsed / TICK_NS;

        if (defect == WRAP && wrapped_tick(ticks) < 0) {
            emit("read", "{\"tick\":%lld}", wrapped_tick(ticks));
            emit("fail", "{\"reason\":\"wrap\"}");
            return 3;
        }

        for (; hours_done < elapsed / HOUR_NS; hours_done++) {
            used++; /* one alarm per hour */
            unsigned long long id = next_id++;
            if (defect == TABLE) {
                /* PLANTED: the alarm is permanent and never freed. */
                emit("alarm_add", "{\"id\":%llu,\"transient\":false}", id);
                emit("table_used", "{\"used\":%u,\"capacity\":%d}", used, TABLE_SLOTS);
                if (used == TABLE_SLOTS) {
                    emit("fail", "{\"reason\":\"table\"}");
                    return 3;
                }
            } else {
                used--; /* fixed: freed when it has rung */
            }
        }

        for (; days_done < elapsed / DAY_NS; days_done++) {
            if (defect == WRAP) emit("read", "{\"tick\":%lld}", wrapped_tick((days_done + 1) * (DAY_NS / TICK_NS)));
            if (defect == NONE) {
                emit("read", "{\"tick\":%llu}", (unsigned long long)((days_done + 1) * (DAY_NS / TICK_NS)));
                emit("table_used", "{\"used\":%u,\"capacity\":%d}", used, TABLE_SLOTS);
            }
        }

        if (elapsed >= horizon_days * DAY_NS) {
            if (defect == NONE) emit("horizon", "{\"day\":%llu}", (unsigned long long)horizon_days);
            return 0;
        }
    }
}
