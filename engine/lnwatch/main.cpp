// lnwatch: Long Night's own watchdog, on a private pulse timer.
//
// lnwatch creates a private channel, connects to it as a side channel and
// arms a periodic CLOCK_MONOTONIC timer that delivers a pulse there
// (SIGEV_PULSE). On each pulse it does two things.
//
// 1. It reads both twins' heartbeat rings: the breath pages each ventd writes
//    after every wake (engine/include/ln_breath.h, /ln-breath-rt and
//    /ln-breath-aged). A twin is FRESH while its page's sample count keeps
//    moving, STALE once the count has not moved for --stale-ms of real time
//    (or after its writer exited), and ABSENT while it has no readable page.
//    A new writer lifetime (a restart) shows as a new token and counts as
//    moving. The real-time copy wakes every 100 ms, so STALE means it has
//    stopped. The aged copy goes STALE when it stops for good after its
//    planted failure, until SLM restarts it. Each change of state goes to
//    slog2 (buffer set lnwatch) with the twin's pid.
//
// 2. It rewrites its heartbeat file: "seq misses pid period_ms rt=STATE
//    aged=STATE". A beat counts as missed when its pulse arrives more than one
//    period after it was due on the monotonic clock, or when expirations were
//    folded into one pulse (timer_getoverrun). lnbridge reports the watchdog UP
//    while the file changes within three periods (at least 1 s) and lnwatch's
//    pid is alive, DOWN otherwise.
//
// The miss count is a count of our own watchdog's late pulses. It goes only
// to the heartbeat file and to standard error, which the bench keeps private
// (.private/); it is never sent to the panel. The file holds the twins'
// states, never their sample counts: counts against real beats are a rate.
//
// Usage: lnwatch [--period-ms N] [--beat PATH] [--prio N] [--runmask HEX]
//                [--breath-prefix NAME] [--stale-ms N]
// Prototype, not for real-world use.

#include <cerrno>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <string>

#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <sys/mman.h>
#include <sys/neutrino.h>
#include <sys/stat.h>
#include <unistd.h>

#include "../include/ln_breath.h"
#include "../include/ln_slog.h"

namespace {

struct Options {
    unsigned period_ms = 100;
    const char *beat = "/tmp/ln-bench/lnwatch.beat";
    int priority = 50;
    unsigned runmask = 0x1; // CPU 0; QNX 8 accepts one CPU or all of them, not a subset
    std::string breath_prefix = "/ln-breath";
    unsigned stale_ms = 1000;
};

volatile sig_atomic_t stop_requested = 0;

void on_signal(int) { stop_requested = 1; }

[[noreturn]] void die(const char *what)
{
    std::fprintf(stderr, "lnwatch: %s: %s\n", what, std::strerror(errno));
    std::exit(1);
}

[[noreturn]] void usage()
{
    std::fprintf(stderr, "usage: lnwatch [--period-ms N] [--beat PATH] [--prio N] [--runmask HEX]\n"
                         "               [--breath-prefix NAME] [--stale-ms N]\n");
    std::exit(2);
}

Options parse(int argc, char **argv)
{
    Options o;
    for (int i = 1; i < argc; i++) {
        std::string a = argv[i];
        if (i + 1 >= argc) usage();
        const char *v = argv[++i];
        char *end = nullptr;
        unsigned long n = std::strtoul(v, &end, a == "--runmask" ? 16 : 10);
        if (a == "--beat") {
            o.beat = v;
            continue;
        }
        if (a == "--breath-prefix") {
            if (v[0] != '/' || std::strlen(v) > 24) usage();
            o.breath_prefix = v;
            continue;
        }
        if (end == v || *end != '\0') usage();
        if (a == "--period-ms" && n >= 10 && n <= 10000) o.period_ms = static_cast<unsigned>(n);
        else if (a == "--prio" && n >= 1 && n <= 63) o.priority = static_cast<int>(n);
        else if (a == "--runmask" && n != 0 && n <= 0xffffffffUL) o.runmask = static_cast<unsigned>(n);
        else if (a == "--stale-ms" && n >= 100 && n <= 60000) o.stale_ms = static_cast<unsigned>(n);
        else usage();
    }
    return o;
}

std::uint64_t mono_ns()
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return static_cast<std::uint64_t>(ts.tv_sec) * 1'000'000'000ULL + static_cast<std::uint64_t>(ts.tv_nsec);
}

// --- the twins' heartbeat rings ----------------------------------------------

struct Ring {
    const char *twin;
    std::string name;
    std::uint64_t token = 0, seq = 0;
    std::uint32_t pid = 0;
    bool seen = false;            // a sample has been read from this writer lifetime
    std::uint64_t moved_ns = 0;   // when the sample count last moved
    const char *state = "ABSENT";
};

enum class Page { Missing, Unstable, Read };

// One stable read of a page: the writer's token, sample count and pid.
// Missing when there is no page of our layout; Unstable when the page is
// there but no read came out stable (a writer stopped in the middle of a
// sample leaves its sequence lock odd).
Page read_page(const std::string &name, std::uint64_t &token, std::uint64_t &seq, std::uint32_t &pid)
{
    int fd = shm_open(name.c_str(), O_RDONLY, 0);
    if (fd < 0) return Page::Missing;
    struct stat st;
    if (fstat(fd, &st) != 0 || st.st_size < static_cast<off_t>(sizeof(ln_breath_page))) {
        close(fd);
        return Page::Missing;
    }
    void *m = mmap(nullptr, sizeof(ln_breath_page), PROT_READ, MAP_SHARED, fd, 0);
    close(fd);
    if (m == MAP_FAILED) return Page::Missing;
    const ln_breath_page *p = static_cast<const ln_breath_page *>(m);
    bool ok = false, ours = p->magic == LN_BREATH_MAGIC && p->version == LN_BREATH_VERSION;
    if (ours) {
        for (int tries = 0; tries < 8 && !ok; tries++) {
            std::uint64_t k1 = __atomic_load_n(&p->token, __ATOMIC_ACQUIRE);
            std::uint64_t g1 = __atomic_load_n(&p->gen, __ATOMIC_ACQUIRE);
            if (g1 & 1) continue;
            seq = __atomic_load_n(&p->seq, __ATOMIC_RELAXED);
            pid = __atomic_load_n(&p->pid, __ATOMIC_RELAXED);
            __atomic_thread_fence(__ATOMIC_ACQUIRE);
            ok = __atomic_load_n(&p->gen, __ATOMIC_RELAXED) == g1 && __atomic_load_n(&p->token, __ATOMIC_RELAXED) == k1;
            token = k1;
        }
    }
    munmap(m, sizeof(ln_breath_page));
    return !ours ? Page::Missing : ok ? Page::Read : Page::Unstable;
}

bool pid_alive(std::uint32_t pid) { return pid > 0 && (kill(static_cast<pid_t>(pid), 0) == 0 || errno == EPERM); }

// Updates one twin's state from its page; logs a change to slog2.
void look(Ring &r, std::uint64_t now, std::uint64_t stale_ns)
{
    std::uint64_t token = 0, seq = 0;
    std::uint32_t pid = 0;
    const char *state;
    Page got = read_page(r.name, token, seq, pid);
    if (got == Page::Unstable) {
        // No new stable sample: the last one stands and ages toward STALE. A
        // page that has never read stable is present but has no writer we
        // know, so it is STALE at once.
        if (!r.seen) {
            r.seen = true;
            r.moved_ns = now;
            r.pid = 0;
        }
        state = now - r.moved_ns > stale_ns || !pid_alive(r.pid) ? "STALE" : "FRESH";
    } else if (got != Page::Read) {
        state = "ABSENT";
        r.seen = false;
    } else {
        if (!r.seen || token != r.token || seq != r.seq) {
            r.moved_ns = now; // first look, a new writer lifetime, or a new sample
            r.seen = true;
        }
        r.token = token;
        r.seq = seq;
        r.pid = pid;
        state = now - r.moved_ns > stale_ns || !pid_alive(pid) ? "STALE" : "FRESH";
    }
    if (std::strcmp(state, r.state) != 0) {
        ln_slog("%s copy heartbeat %s -> %s (pid %u)", r.twin, r.state, state, static_cast<unsigned>(r.pid));
        r.state = state;
    }
}

// --- the watchdog's own pulse ----------------------------------------------

// The pulse timer: our own channel, a side-channel connection to it, and a
// periodic timer whose expiry is a pulse on that connection.
int arm_pulse_timer(unsigned period_ms, int priority, timer_t *timer, std::uint64_t *armed_ns)
{
    int chid = ChannelCreate(_NTO_CHF_PRIVATE);
    if (chid == -1) die("ChannelCreate");
    int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    if (coid == -1) die("ConnectAttach");
    struct sigevent ev;
    SIGEV_PULSE_INIT(&ev, coid, priority, _PULSE_CODE_MINAVAIL, 0);
    if (timer_create(CLOCK_MONOTONIC, &ev, timer) == -1) die("timer_create");
    struct itimerspec its;
    std::memset(&its, 0, sizeof its);
    its.it_value.tv_sec = period_ms / 1000;
    its.it_value.tv_nsec = static_cast<long>(period_ms % 1000) * 1000000L;
    its.it_interval = its.it_value;
    if (timer_settime(*timer, 0, &its, nullptr) == -1) die("timer_settime");
    // Read just after arming: a stall before timer_settime then delays the
    // timer and this reference alike, so on-time pulses are never late.
    *armed_ns = mono_ns();
    return chid;
}

// Writes "seq misses pid period_ms rt=STATE aged=STATE\n" to a temporary file
// and renames it over the beat file, so a reader never sees a half-written
// line. The bridge reads the first four fields; the period tells it how old a
// beat may be.
void write_beat(const std::string &beat, std::uint64_t seq, std::uint64_t misses, unsigned period_ms,
                const Ring &rt, const Ring &aged)
{
    std::string tmp = beat + ".tmp";
    int fd = open(tmp.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) return;
    char line[160];
    int n = std::snprintf(line, sizeof line, "%llu %llu %d %u rt=%s aged=%s\n", static_cast<unsigned long long>(seq),
                          static_cast<unsigned long long>(misses), static_cast<int>(getpid()), period_ms, rt.state,
                          aged.state);
    bool ok = n > 0 && write(fd, line, static_cast<size_t>(n)) == n;
    ok = close(fd) == 0 && ok;
    if (ok) rename(tmp.c_str(), beat.c_str());
}

} // namespace

int main(int argc, char **argv)
{
    Options o = parse(argc, argv);
    ln_slog_open("lnwatch");
    if (ThreadCtl(_NTO_TCTL_RUNMASK, reinterpret_cast<void *>(static_cast<std::uintptr_t>(o.runmask))) == -1)
        die("ThreadCtl(_NTO_TCTL_RUNMASK)");
    struct sched_param sp;
    std::memset(&sp, 0, sizeof sp);
    sp.sched_priority = o.priority;
    if (int e = pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp); e != 0) {
        errno = e;
        die("pthread_setschedparam");
    }
    struct sigaction sa;
    std::memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_signal;
    sigaction(SIGTERM, &sa, nullptr);
    sigaction(SIGINT, &sa, nullptr);

    Ring rt{"rt", o.breath_prefix + "-rt"}, aged{"aged", o.breath_prefix + "-aged"};
    const std::uint64_t stale_ns = static_cast<std::uint64_t>(o.stale_ms) * 1'000'000ULL;
    timer_t timer;
    std::uint64_t t0 = 0;
    int chid = arm_pulse_timer(o.period_ms, o.priority, &timer, &t0);
    std::fprintf(stderr, "lnwatch: ready pid=%d prio=%d runmask=0x%x beat=%s rings=%s-rt,%s-aged\n",
                 static_cast<int>(getpid()), o.priority, o.runmask, o.beat, o.breath_prefix.c_str(),
                 o.breath_prefix.c_str());
    ln_slog("ready: pid %d at priority %d, watching %s-rt and %s-aged", static_cast<int>(getpid()), o.priority,
            o.breath_prefix.c_str(), o.breath_prefix.c_str());
    // A miss is a beat that came more than one period after it was due, read
    // on the monotonic clock: QNX queues timer pulses, so after a pause the late
    // pulses all arrive and timer_getoverrun() alone would count none of them.
    const std::uint64_t period_ns = static_cast<std::uint64_t>(o.period_ms) * 1'000'000ULL;
    std::uint64_t seq = 0, misses = 0;
    while (!stop_requested) {
        struct _pulse pulse;
        if (MsgReceivePulse(chid, &pulse, sizeof pulse, nullptr) == -1) {
            if (errno == EINTR) continue;
            die("MsgReceivePulse");
        }
        if (pulse.code != _PULSE_CODE_MINAVAIL) continue;
        int over = timer_getoverrun(timer);
        if (over > 0) {
            misses += static_cast<std::uint64_t>(over); // expirations folded into this pulse
            seq += static_cast<std::uint64_t>(over);
        }
        ++seq;
        std::uint64_t due = t0 + seq * period_ns;
        std::uint64_t now = mono_ns();
        if (now > due && now - due > period_ns) misses++;
        look(rt, now, stale_ns);
        look(aged, now, stale_ns);
        write_beat(o.beat, seq, misses, o.period_ms, rt, aged);
    }
    std::fprintf(stderr, "lnwatch: stopped beats=%llu misses=%llu\n", static_cast<unsigned long long>(seq),
                 static_cast<unsigned long long>(misses));
    ln_slog("stopped");
    return 0;
}
