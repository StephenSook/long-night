// lnwatch: Long Night's own watchdog, on a private pulse timer.
//
// lnwatch creates a private channel, connects to it as a side channel and
// arms a periodic CLOCK_MONOTONIC timer that delivers a pulse there
// (SIGEV_PULSE). Each pulse it rewrites its heartbeat file (seq, misses, pid,
// period). A beat counts as missed when its pulse arrives more than one
// period after it was due on the monotonic clock, or when expirations were
// folded into one pulse (timer_getoverrun). lnbridge reports the watchdog UP
// while the file changes within three periods (at least 1 s) and lnwatch's
// pid is alive, DOWN otherwise.
//
// The miss count is a count of our own watchdog's late pulses. It goes only
// to the heartbeat file and to standard error, which the bench keeps private
// (.private/); it is never sent to the panel.
//
// Usage: lnwatch [--period-ms N] [--beat PATH] [--prio N] [--runmask HEX]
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
#include <sys/neutrino.h>
#include <unistd.h>

namespace {

struct Options {
    unsigned period_ms = 100;
    const char *beat = "/tmp/ln-bench/lnwatch.beat";
    int priority = 50;
    unsigned runmask = 0x1; // CPU 0; QNX 8 accepts one CPU or all of them, not a subset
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
    std::fprintf(stderr, "usage: lnwatch [--period-ms N] [--beat PATH] [--prio N] [--runmask HEX]\n");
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
        if (end == v || *end != '\0') usage();
        if (a == "--period-ms" && n >= 10 && n <= 10000) o.period_ms = static_cast<unsigned>(n);
        else if (a == "--prio" && n >= 1 && n <= 63) o.priority = static_cast<int>(n);
        else if (a == "--runmask" && n != 0 && n <= 0xffffffffUL) o.runmask = static_cast<unsigned>(n);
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

// Writes "seq misses pid period_ms\n" to a temporary file and renames it over
// the beat file, so a reader never sees a half-written line. The bridge reads
// the period to know how old a beat may be.
void write_beat(const std::string &beat, std::uint64_t seq, std::uint64_t misses, unsigned period_ms)
{
    std::string tmp = beat + ".tmp";
    int fd = open(tmp.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) return;
    char line[96];
    int n = std::snprintf(line, sizeof line, "%llu %llu %d %u\n", static_cast<unsigned long long>(seq),
                          static_cast<unsigned long long>(misses), static_cast<int>(getpid()), period_ms);
    bool ok = n > 0 && write(fd, line, static_cast<size_t>(n)) == n;
    ok = close(fd) == 0 && ok;
    if (ok) rename(tmp.c_str(), beat.c_str());
}

} // namespace

int main(int argc, char **argv)
{
    Options o = parse(argc, argv);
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

    timer_t timer;
    std::uint64_t t0 = 0;
    int chid = arm_pulse_timer(o.period_ms, o.priority, &timer, &t0);
    std::fprintf(stderr, "lnwatch: ready pid=%d prio=%d runmask=0x%x beat=%s\n", static_cast<int>(getpid()),
                 o.priority, o.runmask, o.beat);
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
        write_beat(o.beat, seq, misses, o.period_ms);
    }
    std::fprintf(stderr, "lnwatch: stopped beats=%llu misses=%llu\n", static_cast<unsigned long long>(seq),
                 static_cast<unsigned long long>(misses));
    return 0;
}
