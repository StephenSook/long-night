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
 *   The fixed build (ventd-fixed: this file built with VENTD_FIXED_BUILD, see
 *   ventd/Makefile) has both planted defects compiled out: whatever --defect
 *   says, it runs the fixed paths above. The bench's F key swaps the aged copy
 *   to this build at its next start (warpctl swap-fixed).
 *
 *   --seed N        (table only) the ward-seeded scenario: each virtual hour,
 *                   besides its permanent alarm, a SplitMix64 draw seeded with
 *                   N adds a transient alarm one hour in four, freed 12 hours
 *                   later (scenarios/ward-seeded.json; host/refmodel.py gives
 *                   the same events). The table fills earlier and less
 *                   regularly, which is what the failure-day forecast is for.
 *
 * Events go to standard output, one per line: `kind {json}`. Under warp-run
 * --events that is /dev/warp, and warpd stamps each line with virtual time.
 *
 *   --breath-shm NAME  (off by default; counted runs never pass it) after every
 *                   wake, write the sample count, ventd's own elapsed clock in
 *                   ms and its breath waveform into a shared-memory page
 *                   (engine/include/ln_breath.h). Memory writes only: no system
 *                   call per sample and no log line. lnbridge reads the page.
 *
 * Exit status: 0 horizon reached, 3 failure detected, 1 clock or shared-memory
 * error, 2 usage.
 */
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#include "../engine/include/ln_breath.h"

#define NS_PER_S 1000000000ULL
#define TICK_NS 10000000ULL /* 10 ms */
#define HOUR_NS (3600ULL * NS_PER_S)
#define DAY_NS (24ULL * HOUR_NS)
#define TABLE_SLOTS 4096
#define WARD_TRANSIENT_HOURS 12 /* scenarios/ward-seeded.json transient_lifetime_hours */
#define WARD_DRAW_MODULUS 4     /* scenarios/ward-seeded.json transient_draw_modulus */
#define WARD_QUEUE 16           /* at most WARD_TRANSIENT_HOURS transients are live */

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
    fprintf(stderr, "usage: ventd --defect table|wrap|none [--period-ms N] [--days N] [--seed N] [--breath-shm NAME]\n");
    exit(2);
}

/* A whole decimal number; anything else, "1x" included, is a usage error. */
static uint64_t number(const char *v)
{
    char *end = NULL;
    errno = 0;
    uint64_t n = strtoull(v, &end, 10);
    if (v[0] < '0' || v[0] > '9' || *end != '\0' || errno != 0) usage();
    return n;
}

/* SplitMix64, the generator host/refmodel.py uses for the ward-seeded scenario. */
static uint64_t splitmix64(uint64_t *state)
{
    uint64_t z = (*state += 0x9E3779B97F4A7C15ULL);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

static struct ln_breath_page *breath_open(const char *name)
{
    /* A fresh object for each writer lifetime, readable by its owner only. */
    shm_unlink(name);
    int fd = shm_open(name, O_RDWR | O_CREAT | O_EXCL, 0600);
    if (fd < 0 || ftruncate(fd, sizeof(struct ln_breath_page)) != 0) _exit(1);
    struct ln_breath_page *p = mmap(NULL, sizeof *p, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (p == MAP_FAILED) _exit(1);
    __atomic_store_n(&p->gen, 1, __ATOMIC_RELAXED);
    p->magic = LN_BREATH_MAGIC;
    p->version = LN_BREATH_VERSION;
    /* The token must differ between lifetimes even when the pid is reused and
     * the (virtual) clock starts again at zero, so it comes from /dev/urandom;
     * without it ventd exits 1 rather than reuse a token. */
    uint64_t token = 0;
    int rnd = open("/dev/urandom", O_RDONLY);
    if (rnd < 0 || read(rnd, &token, sizeof token) != (ssize_t)sizeof token) _exit(1); /* fail closed */
    close(rnd);
    p->token = token;
    p->pid = (uint32_t)getpid();
    p->seq = 0;
    p->app_ms = 0;
    p->value_ppm = 0;
    __atomic_store_n(&p->gen, 2, __ATOMIC_RELEASE);
    return p;
}

/* One sample: a sequence-locked write of the breath waveform at the program's
 * own elapsed time. The waveform is 0.5 - 0.5 cos(2 pi t / cycle). */
static void breath_write(struct ln_breath_page *p, uint64_t seq, uint64_t elapsed_ns)
{
    uint64_t ms = elapsed_ns / 1000000ULL;
    double phase = (double)(ms % LN_BREATH_CYCLE_MS) / (double)LN_BREATH_CYCLE_MS;
    uint32_t ppm = (uint32_t)lround(1e6 * (0.5 - 0.5 * cos(6.283185307179586 * phase)));
    uint64_t gen = __atomic_load_n(&p->gen, __ATOMIC_RELAXED);
    __atomic_store_n(&p->gen, gen + 1, __ATOMIC_RELAXED);
    __atomic_thread_fence(__ATOMIC_RELEASE);
    __atomic_store_n(&p->seq, seq, __ATOMIC_RELAXED);
    __atomic_store_n(&p->app_ms, ms, __ATOMIC_RELAXED);
    __atomic_store_n(&p->value_ppm, ppm, __ATOMIC_RELAXED);
    __atomic_store_n(&p->gen, gen + 2, __ATOMIC_RELEASE);
}

int main(int argc, char **argv)
{
    enum defect defect = NONE;
    int have_defect = 0;
    uint64_t period_ms = 10, horizon_days = 3652;
    const char *breath_name = NULL;
    int seeded = 0;
    uint64_t rng = 0;
    for (int i = 1; i < argc; i++) {
        if (i + 1 < argc && strcmp(argv[i], "--defect") == 0) {
            const char *d = argv[++i];
            have_defect = 1;
            if (strcmp(d, "table") == 0) defect = TABLE;
            else if (strcmp(d, "wrap") == 0) defect = WRAP;
            else if (strcmp(d, "none") == 0) defect = NONE;
            else usage();
        } else if (i + 1 < argc && strcmp(argv[i], "--period-ms") == 0) {
            period_ms = number(argv[++i]);
        } else if (i + 1 < argc && strcmp(argv[i], "--days") == 0) {
            horizon_days = number(argv[++i]);
        } else if (i + 1 < argc && strcmp(argv[i], "--seed") == 0) {
            rng = number(argv[++i]);
            seeded = 1;
        } else if (i + 1 < argc && strcmp(argv[i], "--breath-shm") == 0) {
            breath_name = argv[++i];
            if (breath_name[0] != '/') usage();
        } else {
            usage();
        }
    }
    /* At most 100 years (36,525 days) for the horizon and for one period, so
     * neither in ns, nor the last wake's deadline, can wrap 64 bits. */
    if (!have_defect || period_ms == 0 || period_ms > 36525 * (DAY_NS / 1000000ULL) || horizon_days == 0 ||
        horizon_days > 36525 || (seeded && defect != TABLE))
        usage();
#ifdef VENTD_FIXED_BUILD
    /* The fix: no planted defect is compiled into this build. */
    defect = NONE;
    seeded = 0;
#endif
    const uint64_t period = period_ms * 1000000ULL;

    unsigned used = 0;           /* alarm table slots in use */
    unsigned long long next_id = 1;
    /* Live transient alarms, oldest first: the hour each is freed, and its id. */
    uint64_t tq_hour[WARD_QUEUE];
    unsigned long long tq_id[WARD_QUEUE];
    unsigned tq_head = 0, tq_len = 0;
    uint64_t hours_done = 0, days_done = 0;
    struct ln_breath_page *breath = breath_name ? breath_open(breath_name) : NULL;
    const uint64_t start = mono_ns();
    if (breath) breath_write(breath, 0, 0);

    if (defect == TABLE) emit("table_used", "{\"used\":0,\"capacity\":%d}", TABLE_SLOTS);
    if (defect == WRAP) emit("read", "{\"tick\":%lld}", 0LL);

    for (uint64_t k = 1;; k++) {
        sleep_until(start + k * period);
        uint64_t elapsed = mono_ns() - start;
        uint64_t ticks = elapsed / TICK_NS;
        if (breath) breath_write(breath, k, elapsed);

        if (defect == WRAP && wrapped_tick(ticks) < 0) {
            emit("read", "{\"tick\":%lld}", wrapped_tick(ticks));
            emit("fail", "{\"reason\":\"wrap\"}");
            return 3;
        }

        for (; hours_done < elapsed / HOUR_NS; hours_done++) {
            const uint64_t hour = hours_done + 1;
            int extra = 0;
            if (seeded) {
                extra = splitmix64(&rng) % WARD_DRAW_MODULUS == 0;
                while (tq_len > 0 && tq_hour[tq_head] == hour) {
                    used--;
                    emit("alarm_free", "{\"id\":%llu,\"transient\":true}", tq_id[tq_head]);
                    tq_head = (tq_head + 1) % WARD_QUEUE;
                    tq_len--;
                }
            }
            used++; /* one alarm per hour */
            unsigned long long id = next_id++;
            if (defect == TABLE) {
                /* PLANTED: the alarm is permanent and never freed. */
                emit("alarm_add", "{\"id\":%llu,\"transient\":false}", id);
                if (extra && used < TABLE_SLOTS && tq_len < WARD_QUEUE) {
                    used++;
                    unsigned long long tid = next_id++;
                    emit("alarm_add", "{\"id\":%llu,\"transient\":true}", tid);
                    unsigned slot = (tq_head + tq_len++) % WARD_QUEUE;
                    tq_hour[slot] = hour + WARD_TRANSIENT_HOURS;
                    tq_id[slot] = tid;
                }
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
