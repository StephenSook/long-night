// lnbridge: the bench's event stream for the panel (docs/PANEL-PROTOCOL.md v1).
//
// lnbridge serves two GETs on TCP port 8080: /events (server-sent events) and
// /snapshot.json. QEMU forwards the port to 127.0.0.1 on the Mac. It takes
// one command, POST /swap-fixed (the panel's F key): it runs `warpctl
// swap-fixed`, which asks warpd to start the aged copy's next run on the fixed
// build. Nothing reaches the running aged copy (engine/warpctl/warpctl.c). It
// is taken only from the host's forward and with the bench's secret token.
// A browser asks first with OPTIONS /swap-fixed (its CORS preflight), answered
// only for a page on this Mac. Anything else gets 404 and is closed.
//
// What it reads, all on the guest, all read-only:
//   <bench>/rt.starts, <bench>/aged.starts  one pid per line, appended by the
//       twins' start scripts; the last line is the current process, the line
//       count less one is the restart count since the bench folder was made
//       (bench.py makes it fresh; /tmp on this guest image survives a reboot)
//   /proc/<pid>/exefile, then that file      the twin's executable, hashed
//   /ln-breath-rt, /ln-breath-aged            ventd's breath pages (shm, read
//       only; engine/include/ln_breath.h)
//   <bench>/aged.logs                         the aged copy's warpd logs, one
//       path per line; lnbridge follows them for `fail` events, for each
//       run's result footer (its normalized event hash, sent as the fault's
//       receipt_sha256) and for table_used events. It never opens /dev/warp
//       itself; only the warpctl child of POST /swap-fixed does.
//   With --forecast-helper, once a run's log passes the cutoff day (20) with
//   no fault yet, a low-priority child runs the helper (python3, the same
//   host/forecast.py code) on that log's samples up to the cutoff. If it
//   finishes while the log still has no fail line, the run's fault frame
//   carries its interval as forecast_interval. Its output goes to
//   <bench>/forecast-<run>.json.
//   <bench>/lnwatch.beat                      the watchdog's heartbeat file
//   `busybox date` and `uname -a`             sent verbatim (no date binary here)
//
// Every value on the wire is either a state, a hash, a count of restarts, the
// programs' own clocks or the virtual failure day. Nothing on the wire is a
// QNX timing or performance number, and lnbridge computes nothing from the two
// twins' clocks (no ratio, no rate).
//
// Usage: lnbridge [--port N] [--bench DIR] [--prio N] [--runmask HEX] [--warpctl PATH]
//                 [--forecast-helper PATH] [--python PATH] [--forecast-cutoff-day N]
// Prototype, not for real-world use.

#include <algorithm>
#include <cctype>
#include <cerrno>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <fstream>
#include <map>
#include <memory>
#include <string>
#include <vector>

#include <arpa/inet.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <poll.h>
#include <pthread.h>
#include <sched.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/wait.h>
#ifdef __QNXNTO__
#include <sys/neutrino.h>
#endif
#ifdef __APPLE__
#include <libproc.h>
#endif
#include <sys/socket.h>
#include <unistd.h>

#include "../include/ln_breath.h"
#include "../warpd/sha256.hpp"

namespace {

struct Options {
    int port = 8080;
    std::string bench = "/tmp/ln-bench";
    int priority = 35;
    unsigned runmask = 0x4; // CPU 2; this guest accepts one CPU or all of them, not a subset
    std::string shm_prefix = "/ln-breath"; // breath pages: <prefix>-rt, <prefix>-aged
    std::size_t max_clients = 8;           // more connections than this get 503
    std::uint64_t request_deadline_ms = 2000; // a request not complete by then is dropped
    std::string twin_exe = "ventd,ventd-fixed"; // a twin is reported once its pid runs one of these programs
    std::string warpctl;                        // POST /swap-fixed runs this; default <bench>/bin/warpctl
    std::string forecast_helper;                // off unless given
    std::string python = "python3";
    unsigned forecast_cutoff_day = 20;
    // POST /swap-fixed is taken only from this peer: QEMU user networking's
    // host forward arrives from 10.0.2.2, so a process inside the guest cannot
    // ask the bridge (which runs as root) to swap for it.
    std::string swap_peer = "10.0.2.2";
    // And it needs the bench's secret token in an X-Swap-Token header. The
    // token is read once at start from --swap-token-file, a regular file owned
    // by the bridge's own user with no group or other access; without one, no
    // request may press F.
    std::string swap_token_file;
    // This image has no date binary; busybox's date applet is the guest's date.
    std::string date_command = "/usr/bin/busybox date";
};
Options opt;

constexpr std::size_t kMaxFrame = 16 * 1024;
constexpr std::size_t kMaxBacklog = 1 << 20;
constexpr std::uint64_t kSampleNs = 100'000'000;    // how often lnbridge looks
constexpr std::uint64_t kHeartbeatNs = 400'000'000; // protocol: every 400 ms
constexpr std::uint64_t kDateNs = 5'000'000'000;    // protocol: every 5 s
constexpr std::uint64_t kBeatStaleNs = 1'000'000'000;
constexpr std::uint64_t kHoldNs = 2'000'000'000; // longest wait for a log to settle before STOPPED
constexpr std::uint64_t kDateLimitNs = 2'000'000'000; // a date child still running then is killed
constexpr int kAcceptsPerPass = 8;                    // new connections taken per loop pass
constexpr std::uint64_t kSwapLimitNs = 3'000'000'000;       // a warpctl child still running then is killed
constexpr std::uint64_t kForecastLimitNs = 300'000'000'000; // a forecast child still running then is killed
constexpr std::uint64_t kDayNs = 86'400'000'000'000ULL;

[[noreturn]] void die(const char *what)
{
    std::fprintf(stderr, "lnbridge: %s: %s\n", what, std::strerror(errno));
    std::exit(1);
}

[[noreturn]] void usage()
{
    std::fprintf(stderr, "usage: lnbridge [--port N] [--bench DIR] [--prio N] [--runmask HEX] [--shm-prefix NAME]\n"
                         "                [--max-clients N] [--request-deadline-ms N] [--twin-exe NAME]\n"
                         "                [--date-command \"PATH ARGS\"] [--warpctl PATH] [--forecast-helper PATH]\n"
                         "                [--python PATH] [--forecast-cutoff-day N] [--swap-peer IPV4]\n"
                         "                [--swap-token-file PATH]\n");
    std::exit(2);
}

std::uint64_t now_ns()
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return static_cast<std::uint64_t>(ts.tv_sec) * 1'000'000'000ULL + static_cast<std::uint64_t>(ts.tv_nsec);
}

// A JSON string literal, quotes included. Bytes 0x80 and up pass through, so
// UTF-8 text stays UTF-8.
std::string jstr(const std::string &s)
{
    std::string out = "\"";
    for (unsigned char c : s) {
        if (c == '"' || c == '\\') {
            out += '\\';
            out += static_cast<char>(c);
        } else if (c == '\n') {
            out += "\\n";
        } else if (c == '\r') {
            out += "\\r";
        } else if (c == '\t') {
            out += "\\t";
        } else if (c < 0x20) {
            char b[8];
            std::snprintf(b, sizeof b, "\\u%04x", c);
            out += b;
        } else {
            out += static_cast<char>(c);
        }
    }
    return out + "\"";
}

std::string run_text(const char *cmd)
{
    std::string out;
    FILE *f = popen(cmd, "r");
    if (!f) return out;
    char buf[512];
    std::size_t n;
    while ((n = std::fread(buf, 1, sizeof buf, f)) > 0) out.append(buf, n);
    pclose(f);
    return out;
}

std::string read_file(const std::string &path)
{
    std::ifstream in(path, std::ios::binary);
    if (!in) return {};
    return std::string(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
}

bool pid_alive(int pid)
{
    return pid > 0 && (kill(pid, 0) == 0 || errno == EPERM);
}

// The path of the process's current executable, or "". On QNX
// /proc/<pid>/exefile holds it; on Linux (host tests) /proc/<pid>/exe links to it.
std::string exe_path(int pid)
{
    std::string base = "/proc/" + std::to_string(pid);
#if defined(__QNXNTO__)
    std::string path = read_file(base + "/exefile");
#elif defined(__APPLE__)
    char link[PROC_PIDPATHINFO_MAXSIZE];
    int n = proc_pidpath(pid, link, sizeof link);
    std::string path = n > 0 ? std::string(link, static_cast<std::size_t>(n)) : std::string();
#else
    char link[4096];
    ssize_t n = readlink((base + "/exe").c_str(), link, sizeof link - 1);
    std::string path = n > 0 ? std::string(link, static_cast<std::size_t>(n)) : std::string();
#endif
    while (!path.empty() && (path.back() == '\n' || path.back() == '\0')) path.pop_back();
    return path;
}

// The first 12 hex digits of the SHA-256 of the file at path, or "".
std::string exe_prefix(const std::string &path)
{
    if (path.empty()) return {};
    std::ifstream in(path, std::ios::binary);
    if (!in) return {};
    Sha256 h;
    char buf[65536];
    while (in) {
        in.read(buf, sizeof buf);
        if (in.gcount() > 0) h.update(buf, static_cast<std::size_t>(in.gcount()));
    }
    return h.hex().substr(0, 12);
}

std::string boot_id()
{
    std::string path = opt.bench + "/boot_id";
    std::string id = read_file(path);
    while (!id.empty() && id.back() == '\n') id.pop_back();
    if (!id.empty()) return id;
    unsigned char raw[8] = {};
    int fd = open("/dev/urandom", O_RDONLY);
    if (fd < 0 || read(fd, raw, sizeof raw) != static_cast<ssize_t>(sizeof raw)) die("/dev/urandom");
    close(fd);
    char hex[17];
    for (int i = 0; i < 8; i++) std::snprintf(hex + 2 * i, 3, "%02x", raw[i]);
    id = std::string("guest-") + hex;
    // Written once per bench (the bench makes its folder fresh); a restarted
    // lnbridge in the same bench reads the same id back.
    std::ofstream(path) << id << "\n";
    return id;
}

// --- observations ---------------------------------------------------------

struct Breath {
    bool ok = false;
    std::uint64_t seq = 0, app_ms = 0;
    std::uint32_t value_ppm = 0, pid = 0;
};

struct Twin {
    explicit Twin(const char *n) : name(n) {}
    const char *name;
    std::string shm; // set from --shm-prefix
    std::string starts;
    int pid = 0;
    bool alive = false;
    unsigned restarts = 0;
    std::string exe;
    std::string exe_path; // the executable exe hashes; a launcher's exec changes it
    bool known = false; // a start has been seen
    std::uint64_t token = 0; // the writer lifetime last read
    std::uint64_t hold_since = 0; // when an aged exit was first seen before its log settled
    std::uint64_t last_seq = UINT64_MAX;
    std::string frame; // the last twin payload sent
};

// Reads the twin's breath page. The name is opened and mapped afresh at every
// look and unmapped after it, so a writer that recreated the object (a
// restart, even one that reused the pid) is always the one read. An object
// smaller than the layout is never mapped; a page whose magic, version or
// writer pid is not the twin's is not read. A token that differs from the
// last one read is a new writer lifetime, and its sequence starts again.
Breath read_breath(Twin &t, int pid)
{
    Breath b;
    int fd = shm_open(t.shm.c_str(), O_RDONLY, 0);
    if (fd < 0) return b;
    struct stat st;
    if (fstat(fd, &st) != 0 || st.st_size < static_cast<off_t>(sizeof(ln_breath_page))) {
        close(fd);
        return b;
    }
    void *m = mmap(nullptr, sizeof(ln_breath_page), PROT_READ, MAP_SHARED, fd, 0);
    close(fd);
    if (m == MAP_FAILED) return b;
    const ln_breath_page *p = static_cast<const ln_breath_page *>(m);
    if (p->magic == LN_BREATH_MAGIC && p->version == LN_BREATH_VERSION &&
        static_cast<int>(__atomic_load_n(&p->pid, __ATOMIC_ACQUIRE)) == pid) {
        for (int tries = 0; tries < 8 && !b.ok; tries++) {
            std::uint64_t k1 = __atomic_load_n(&p->token, __ATOMIC_ACQUIRE);
            std::uint64_t g1 = __atomic_load_n(&p->gen, __ATOMIC_ACQUIRE);
            if (g1 & 1) continue;
            b.seq = __atomic_load_n(&p->seq, __ATOMIC_RELAXED);
            b.app_ms = __atomic_load_n(&p->app_ms, __ATOMIC_RELAXED);
            b.value_ppm = __atomic_load_n(&p->value_ppm, __ATOMIC_RELAXED);
            b.pid = __atomic_load_n(&p->pid, __ATOMIC_RELAXED);
            __atomic_thread_fence(__ATOMIC_ACQUIRE);
            if (__atomic_load_n(&p->gen, __ATOMIC_RELAXED) == g1 &&
                __atomic_load_n(&p->token, __ATOMIC_RELAXED) == k1) {
                if (k1 != t.token) {
                    t.token = k1;
                    t.last_seq = UINT64_MAX;
                }
                b.ok = b.value_ppm <= 1'000'000;
            }
        }
    }
    munmap(m, sizeof(ln_breath_page));
    return b;
}

std::string twin_payload(const Twin &t, const char *state, int pid, unsigned restarts, const std::string &exe)
{
    std::string s = "{\"v\":1,\"twin\":\"" + std::string(t.name) + "\",\"state\":\"" + state + "\",\"pid\":";
    s += pid > 0 ? std::to_string(pid) : "null";
    s += ",\"restarts\":" + std::to_string(restarts) + ",\"exe_sha256\":";
    s += exe.empty() ? "null" : jstr(exe);
    return s + "}";
}

struct Fault {
    std::string defect;
    std::uint64_t vns = 0;
};

// One aged run's warpd log, as far as lnbridge has read it.
struct RunLog {
    std::uint64_t offset = 0;
    std::string partial;
    bool settled = false;        // its fail line or its result footer has been read
    bool failed = false;
    Fault fault;
    std::string hash;            // normalized_sha256 from its result footer, once warpd wrote it
    std::uint64_t table_vns = 0; // the virtual instant of its latest table_used event
    std::uint64_t seed = 0;      // the header's scenario seed (the forecast's bootstrap seed)
    int forecast = 0;            // 0 not asked, 1 running, 2 done, 3 failed
    bool forecast_before_fail = false; // done while the log still had no fail line
    std::string low, high;       // the interval the helper printed
};

// The unsigned integer that starts at line[pos], or false.
bool number_at(const std::string &line, std::size_t pos, std::uint64_t &out)
{
    if (pos >= line.size() || line[pos] < '0' || line[pos] > '9') return false;
    char *end = nullptr;
    out = std::strtoull(line.c_str() + pos, &end, 10);
    return end != line.c_str() + pos;
}

// Follows the aged copy's warpd logs (one path per line in aged.logs). Offsets
// persist, so each byte is read once.
struct LogFollower {
    std::map<std::string, RunLog> runs;
    std::vector<std::string> order; // the logs listed in aged.logs, oldest first

    // True when the first `n` logs are all listed and each has its fail line or
    // result footer: the aged copy's first `n` runs have ended in the log, so
    // reporting their end now cannot come before their fault.
    bool settled_first(std::size_t n) const
    {
        if (order.size() < n) return false;
        for (std::size_t i = 0; i < n; i++) {
            auto it = runs.find(order[i]);
            if (it == runs.end() || !it->second.settled) return false;
        }
        return true;
    }

    // Reads every listed log to its end.
    void poll()
    {
        std::string list = read_file(opt.bench + "/aged.logs");
        std::size_t pos = 0;
        while (pos < list.size()) {
            std::size_t nl = list.find('\n', pos);
            if (nl == std::string::npos) break;
            std::string path = list.substr(pos, nl - pos);
            pos = nl + 1;
            if (path.empty()) continue;
            if (std::find(order.begin(), order.end(), path) == order.end()) order.push_back(path);
            follow(path);
        }
    }

    // Reads one log from where the last read stopped. True only when the file
    // was read through to its end.
    bool follow(const std::string &path)
    {
        int fd = open(path.c_str(), O_RDONLY);
        if (fd < 0) return false;
        RunLog &r = runs[path];
        if (lseek(fd, static_cast<off_t>(r.offset), SEEK_SET) < 0) {
            close(fd);
            return false;
        }
        char chunk[65536];
        ssize_t n;
        while ((n = read(fd, chunk, sizeof chunk)) > 0) {
            r.partial.append(chunk, static_cast<std::size_t>(n));
            r.offset += static_cast<std::uint64_t>(n);
        }
        close(fd);
        bool through = n == 0;
        std::size_t start = 0, nl;
        while ((nl = r.partial.find('\n', start)) != std::string::npos) {
            take(r.partial.substr(start, nl - start), r);
            start = nl + 1;
        }
        r.partial.erase(0, start);
        return through;
    }

    // warpd writes canonical JSON, one object per line: the header, events such
    // as {"detail":{"reason":"table"},"kind":"fail",...,"vns":N}, then the result
    // footer with "normalized_sha256".
    static void take(const std::string &line, RunLog &r)
    {
        if (line.find("\"type\":\"header\"") != std::string::npos) {
            std::size_t s = line.find("\"seed\":");
            if (s != std::string::npos) number_at(line, s + 7, r.seed);
            return;
        }
        if (line.find("\"type\":\"result\"") != std::string::npos) {
            r.settled = true;
            std::size_t h = line.find("\"normalized_sha256\":\"");
            if (h != std::string::npos && h + 21 + 64 <= line.size()) {
                std::string hex = line.substr(h + 21, 64);
                if (hex.find_first_not_of("0123456789abcdef") == std::string::npos) r.hash = hex;
            }
            return;
        }
        if (line.find("\"type\":\"event\"") == std::string::npos) return;
        Fault f;
        if (parse_fail(line, f)) {
            r.failed = true;
            r.fault = f;
            r.settled = true;
            return;
        }
        if (line.find("\"kind\":\"table_used\"") != std::string::npos) {
            std::size_t v = line.rfind("\"vns\":");
            std::uint64_t vns = 0;
            if (v != std::string::npos && number_at(line, v + 6, vns)) r.table_vns = vns;
        }
    }

    static bool parse_fail(const std::string &line, Fault &f)
    {
        if (line.find("\"kind\":\"fail\"") == std::string::npos) return false;
        std::size_t r = line.find("\"reason\":\"");
        std::size_t v = line.rfind("\"vns\":");
        if (r == std::string::npos || v == std::string::npos) return false;
        r += 10;
        std::size_t e = line.find('"', r);
        if (e == std::string::npos) return false;
        std::string reason = line.substr(r, e - r);
        if (reason != "table" && reason != "wrap") return false;
        std::uint64_t vns = 0;
        if (!number_at(line, v + 6, vns)) return false;
        f.defect = reason;
        f.vns = vns;
        return true;
    }
};

// A child program whose output is read without blocking the event loop. It
// runs in its own process group at a low priority; one still running after
// its limit is killed with everything it started.
struct Helper {
    pid_t pid = -1;
    int fd = -1;
    bool killed = false;
    std::string out;
    std::uint64_t started = 0;

    bool running() const { return pid > 0; }

    // errors_too: read its stderr as well; otherwise that goes to /dev/null.
    bool start(const std::vector<std::string> &words, std::uint64_t now, bool errors_too = false)
    {
        int fds[2];
        if (words.empty() || pipe(fds) != 0) return false;
        pid_t child = fork();
        if (child < 0) {
            close(fds[0]);
            close(fds[1]);
            return false;
        }
        if (child == 0) {
            setpgid(0, 0);
            dup2(fds[1], STDOUT_FILENO);
            int errors = errors_too ? fds[1] : open("/dev/null", O_WRONLY);
            if (errors >= 0) dup2(errors, STDERR_FILENO);
#ifdef __QNXNTO__
            struct sched_param sp;
            std::memset(&sp, 0, sizeof sp);
            sp.sched_priority = 10; // below the bridge, so it never holds the stream up
            pthread_setschedparam(pthread_self(), SCHED_RR, &sp);
#endif
            std::vector<char *> argv;
            for (auto &w : words) argv.push_back(const_cast<char *>(w.c_str()));
            argv.push_back(nullptr);
            execvp(argv[0], argv.data());
            _exit(127);
        }
        close(fds[1]);
        setpgid(child, child);
        fcntl(fds[0], F_SETFL, fcntl(fds[0], F_GETFL) | O_NONBLOCK);
        fcntl(fds[0], F_SETFD, FD_CLOEXEC);
        pid = child;
        fd = fds[0];
        out.clear();
        killed = false;
        started = now;
        return true;
    }

    // True once the child is gone and reaped; *status is its exit status, or
    // -1 when it was killed or ended on a signal.
    bool service(std::uint64_t now, std::uint64_t limit, int *status)
    {
        if (pid <= 0) return false;
        int st = 0;
        if (!killed) {
            char buf[512];
            ssize_t n;
            while ((n = read(fd, buf, sizeof buf)) > 0)
                if (out.size() < 4096) out.append(buf, static_cast<std::size_t>(n));
            if (n == 0 && waitpid(pid, &st, WNOHANG) == pid) {
                close(fd);
                fd = -1;
                pid = -1;
                *status = WIFEXITED(st) ? WEXITSTATUS(st) : -1;
                return true;
            }
            if (now - started <= limit) return false;
            kill(-pid, SIGKILL);
            kill(pid, SIGKILL);
            close(fd);
            fd = -1;
            killed = true;
        }
        if (waitpid(pid, &st, WNOHANG) != pid) return false;
        pid = -1;
        *status = -1;
        return true;
    }
};

// --- clients --------------------------------------------------------------

struct Client {
    int fd;
    std::uint64_t accepted_ns; // a request must be complete within --request-deadline-ms
    std::string in, out;
    bool streaming = false;
    bool closing = false;
    bool rejected = false; // over the cap: answered 503 once its request line is in
    bool swap_pending = false; // POST /swap-fixed: answered when its warpctl child ends
    std::string peer;          // the client's IPv4 address
};

std::vector<std::unique_ptr<Client>> clients;

void queue(Client &c, const std::string &bytes)
{
    if (c.out.size() + bytes.size() > kMaxBacklog) {
        c.closing = true; // a reader that stopped reading is dropped
        return;
    }
    c.out += bytes;
}

std::string frame(const char *event, const std::string &payload)
{
    std::string f = std::string("event: ") + event + "\ndata: " + payload + "\n\n";
    return f.size() <= kMaxFrame ? f : std::string();
}

void broadcast(const char *event, const std::string &payload)
{
    std::string f = frame(event, payload);
    if (f.empty()) return;
    for (auto &c : clients)
        if (c->streaming) queue(*c, f);
}

// --- the bench state ------------------------------------------------------

struct Bench {
    std::string hello;
    Twin twins[2] = {Twin("rt"), Twin("aged")};
    LogFollower logs;
    std::string fault_sent; // the newest fault payload sent; empty until the first fault
    std::map<std::string, std::string> fault_by_run; // each failed run's log -> its last payload sent
    Helper forecaster;
    std::string forecast_path; // the log the running forecast reads
    std::string date, watchdog;
    std::string beat_seen;
    bool beat_read = false;        // the beat file has been read once
    std::uint64_t beat_changed = 0; // when it was last seen to change; 0 if never

    // The newest run with a fault, as a frame payload: its defect and day, its
    // normalized event hash once warpd has written the footer (null before),
    // and the forecast interval if the forecast was computed from that run's
    // log before its fail line was in it.
    static std::string fault_payload(const RunLog &r)
    {
        char day[64];
        std::snprintf(day, sizeof day, "%.6f", static_cast<double>(r.fault.vns) / 86400e9);
        std::string s = "{\"v\":1,\"twin\":\"aged\",\"defect\":";
        s += jstr(r.fault.defect);
        s += ",\"virtual_day\":";
        s += day;
        s += ",\"receipt_sha256\":";
        s += r.hash.empty() ? std::string("null") : jstr(r.hash);
        if (r.forecast == 2 && r.forecast_before_fail) s += ",\"forecast_interval\":[" + r.low + "," + r.high + "]";
        return s + "}";
    }

    // Sends the newest run's fault when it is new or has changed (its hash or
    // its forecast arrived).
    void refresh_fault()
    {
        // Each failed run's fault goes out once it is seen, in log order, even
        // when it reads exactly like an earlier run's; it goes out again when
        // its hash or forecast arrives. The newest is the one a new client gets.
        for (const std::string &path : logs.order) {
            auto it = logs.runs.find(path);
            if (it == logs.runs.end() || !it->second.failed) continue;
            std::string payload = fault_payload(it->second);
            std::string &sent = fault_by_run[path];
            if (payload != sent) {
                sent = payload;
                broadcast("fault", payload);
            }
            fault_sent = payload;
        }
    }

    // Reads every listed aged log to its end, sends any new or changed fault,
    // and starts or collects the forecast.
    void poll_faults(std::uint64_t now)
    {
        logs.poll();
        refresh_fault();
        tick_forecast(now);
    }

    // The interval bounds from the helper's one JSON line: "low":X ... "high":Y.
    static bool interval(const std::string &out, std::string &low, std::string &high)
    {
        auto field = [&](const char *key, std::string &v) {
            std::size_t k = out.find(key);
            if (k == std::string::npos) return false;
            k += std::strlen(key);
            while (k < out.size() && (out[k] == ' ' || out[k] == '\t')) k++; // json.dumps puts a space after ':'
            std::size_t e = out.find_first_not_of("0123456789.eE+-", k);
            v = out.substr(k, (e == std::string::npos ? out.size() : e) - k);
            char *end = nullptr;
            double d = std::strtod(v.c_str(), &end);
            return !v.empty() && end == v.c_str() + v.size() && d == d && d >= 0 && d < 1e7;
        };
        return field("\"low\":", low) && field("\"high\":", high) && std::strtod(low.c_str(), nullptr) <=
                                                                         std::strtod(high.c_str(), nullptr);
    }

    void tick_forecast(std::uint64_t now)
    {
        if (opt.forecast_helper.empty()) return;
        if (forecaster.running()) {
            int status = 0;
            if (!forecaster.service(now, kForecastLimitNs, &status)) return;
            // That run's log, read through to its end now and ending on a whole
            // record: was its fail line already there? warpd may be in the middle
            // of a line, so a few short reads are allowed; if the log cannot be
            // read to a record boundary, the forecast stays off the card.
            bool read = false;
            for (int tries = 0; tries < 5 && !read; tries++) {
                read = logs.follow(forecast_path) && logs.runs[forecast_path].partial.empty();
                if (!read) usleep(20000);
            }
            RunLog &r = logs.runs[forecast_path];
            bool ok = read && status == 0 && interval(forecaster.out, r.low, r.high);
            r.forecast = ok ? 2 : 3;
            r.forecast_before_fail = ok && !r.failed;
            std::string stem = forecast_path.substr(forecast_path.rfind('/') + 1);
            if (stem.size() > 6 && stem.compare(stem.size() - 6, 6, ".jsonl") == 0) stem = stem.substr(0, stem.size() - 6);
            std::ofstream(opt.bench + "/forecast-" + stem + ".json")
                << "{\"log\":" << jstr(stem + ".jsonl") << ",\"cutoff_day\":" << opt.forecast_cutoff_day
                << ",\"helper_exit\":" << status << ",\"helper_output\":" << jstr(forecaster.out)
                << ",\"log_read_to_end\":" << (read ? "true" : "false")
                << ",\"fail_line_in_log_when_done\":" << (r.failed ? "true" : "false")
                << ",\"on_fault_card\":" << (r.forecast_before_fail ? "true" : "false") << "}\n";
            refresh_fault();
            return;
        }
        if (logs.order.empty()) return;
        const std::string path = logs.order.back();
        RunLog &r = logs.runs[path];
        if (r.forecast != 0 || r.failed || r.table_vns <= opt.forecast_cutoff_day * kDayNs) return;
        std::vector<std::string> words = {opt.python, "-I", opt.forecast_helper, "--log", path, "--cutoff-day",
                                          std::to_string(opt.forecast_cutoff_day), "--seed", std::to_string(r.seed)};
        if (forecaster.start(words, now)) {
            r.forecast = 1;
            forecast_path = path;
        } else {
            r.forecast = 3;
        }
    }

    static bool twin_program(const std::string &base)
    {
        for (std::size_t pos = 0; pos <= opt.twin_exe.size();) {
            std::size_t c = opt.twin_exe.find(',', pos);
            if (c == std::string::npos) c = opt.twin_exe.size();
            if (c > pos && opt.twin_exe.compare(pos, c - pos, base) == 0 && base.size() == c - pos) return true;
            pos = c + 1;
        }
        return false;
    }

    void sample_twin(Twin &t, std::uint64_t now)
    {
        std::string text = read_file(t.starts);
        std::vector<int> pids;
        std::size_t pos = 0;
        while (pos < text.size()) {
            std::size_t nl = text.find('\n', pos);
            if (nl == std::string::npos) break;
            int p = std::atoi(text.substr(pos, nl - pos).c_str());
            if (p > 0) pids.push_back(p);
            pos = nl + 1;
        }
        if (pids.empty()) return;
        int pid = pids.back();
        unsigned restarts = static_cast<unsigned>(pids.size() - 1);
        bool alive = pid_alive(pid);
        // The aged copy can end a moment before its warpd log shows the fail
        // line. Hold its STOPPED (up to kHoldNs) until that log settles, so the
        // fault always goes out first: for an exit, the newest log; for a
        // restart (a new pid), every log but the new run's.
        // A new start line is a new start even if the pid number was reused.
        bool replaced = t.known && (pid != t.pid || restarts != t.restarts);
        bool ended = t.known && t.alive && (replaced || !alive);
        if (std::strcmp(t.name, "aged") == 0 && ended) {
            // Read every listed log to its end first, then wait until the logs
            // of every run that has ended are listed and settled: for an exit,
            // runs 1 to restarts + 1; for a replacement, runs 1 to restarts.
            poll_faults(now);
            if (!logs.settled_first(replaced ? restarts : restarts + 1)) {
                if (t.hold_since == 0) t.hold_since = now;
                if (now - t.hold_since < kHoldNs) return;
            }
        }
        t.hold_since = 0;
        if (replaced) {
            if (t.alive) {
                // Kept for a client that joins before the new pid runs the program.
                t.frame = twin_payload(t, "STOPPED", t.pid, t.restarts, t.exe);
                broadcast("twin", t.frame);
            }
            t.alive = false;
            t.last_seq = UINT64_MAX;
            t.exe.clear();
            t.exe_path.clear();
        }
        t.known = true;
        t.pid = pid;
        // A start script records its own pid and then execs the program. Until
        // that pid runs the program (--twin-exe), nothing is reported for it, so
        // no frame carries the launcher's hash. Hash again if the path changes.
        if (alive) {
            std::string path = exe_path(pid);
            std::string base = path.substr(path.rfind('/') == std::string::npos ? 0 : path.rfind('/') + 1);
            // An unknown path is not the program: nothing is reported for it.
            if (path.empty() || !twin_program(base)) return;
            if (path != t.exe_path) {
                t.exe_path = path;
                t.exe = exe_prefix(path);
            }
        }
        t.restarts = restarts;
        t.alive = alive;
        std::string payload = twin_payload(t, alive ? "ALIVE" : "STOPPED", pid, restarts, t.exe);
        if (payload != t.frame) {
            t.frame = payload;
            broadcast("twin", payload);
        }
        if (!alive) return;
        Breath b = read_breath(t, pid);
        if (!b.ok || static_cast<int>(b.pid) != pid || b.seq == t.last_seq) return;
        t.last_seq = b.seq;
        char value[32];
        std::snprintf(value, sizeof value, "%.6f", b.value_ppm / 1e6);
        bool aged = std::strcmp(t.name, "aged") == 0;
        broadcast("breath", "{\"v\":1,\"twin\":\"" + std::string(t.name) + "\",\"seq\":" + std::to_string(b.seq) +
                                ",\"" + (aged ? "virtual_ms" : "real_ms") + "\":" + std::to_string(b.app_ms) +
                                ",\"value\":" + value + "}");
    }

    void sample(std::uint64_t now)
    {
        // The log first: a fault and the aged copy's exit seen in the same look
        // go out in the order they happened, fault then STOPPED.
        poll_faults(now);
        for (Twin &t : twins) sample_twin(t, now);
        // The watchdog is UP while its beat file keeps changing and its pid lives.
        std::string beat = read_file(opt.bench + "/lnwatch.beat");
        // A beat counts only once it has been seen to change: an old file left
        // by a stopped watchdog is never UP when the bridge starts.
        if (!beat_read) {
            beat_read = true;
            beat_seen = beat;
        } else if (beat != beat_seen) {
            beat_seen = beat;
            beat_changed = now;
        }
        // lnwatch writes "seq misses pid period_ms". The beat is stale after three
        // of its own periods (at least kBeatStaleNs), so a slow watchdog is not
        // read as a dead one.
        unsigned long long seq = 0, missed = 0, period_ms = 0;
        int wpid = 0;
        int fields = std::sscanf(beat.c_str(), "%llu %llu %d %llu", &seq, &missed, &wpid, &period_ms);
        std::uint64_t stale = fields == 4 ? std::max<std::uint64_t>(3 * period_ms * 1'000'000ULL, kBeatStaleNs) : 0;
        std::string w = fields == 4 && beat_changed != 0 && now - beat_changed < stale && pid_alive(wpid) ? "UP" : "DOWN";
        if (w != watchdog) {
            watchdog = w;
            broadcast("watchdog", "{\"v\":1,\"state\":\"" + w + "\"}");
        }
    }

    // The guest date comes from a child process (--date-command) that the event
    // loop never waits on: its output is read as it arrives, and a child still
    // running after kDateLimitNs is killed and that beat is skipped.
    pid_t date_pid = -1;
    bool date_killed = false; // killed on timeout, not yet reaped
    int date_fd = -1;
    std::string date_out;
    std::uint64_t date_started = 0;

    void tick_date(std::uint64_t now)
    {
        if (date_pid > 0) return; // the last one is still running
        std::vector<std::string> words;
        for (std::size_t pos = 0; pos < opt.date_command.size();) {
            std::size_t sp = opt.date_command.find(' ', pos);
            std::string w = opt.date_command.substr(pos, sp == std::string::npos ? std::string::npos : sp - pos);
            if (!w.empty()) words.push_back(w);
            if (sp == std::string::npos) break;
            pos = sp + 1;
        }
        int fds[2];
        if (words.empty() || pipe(fds) != 0) return;
        pid_t child = fork();
        if (child < 0) {
            close(fds[0]);
            close(fds[1]);
            return;
        }
        if (child == 0) {
            setpgid(0, 0); // its own process group, so a timeout can kill everything it started
            dup2(fds[1], STDOUT_FILENO);
            int null = open("/dev/null", O_WRONLY);
            if (null >= 0) dup2(null, STDERR_FILENO);
            std::vector<char *> argv;
            for (auto &w : words) argv.push_back(w.data());
            argv.push_back(nullptr);
            execv(argv[0], argv.data());
            _exit(127);
        }
        close(fds[1]);
        setpgid(child, child); // also from here, whichever runs first
        fcntl(fds[0], F_SETFL, fcntl(fds[0], F_GETFL) | O_NONBLOCK);
        fcntl(fds[0], F_SETFD, FD_CLOEXEC);
        date_pid = child;
        date_fd = fds[0];
        date_out.clear();
        date_started = now;
    }

    void service_date(std::uint64_t now)
    {
        if (date_pid <= 0) return;
        if (date_killed) {
            // Killed earlier: forget it only once waitpid has reaped it.
            int st = 0;
            if (waitpid(date_pid, &st, WNOHANG) != date_pid) return;
            date_killed = false;
            date_pid = -1;
            return;
        }
        char buf[256];
        ssize_t n;
        bool eof = false;
        while ((n = read(date_fd, buf, sizeof buf)) > 0) {
            if (date_out.size() < 512) date_out.append(buf, static_cast<std::size_t>(n));
        }
        if (n == 0) eof = true;
        int status = 0;
        pid_t done = eof ? waitpid(date_pid, &status, WNOHANG) : 0;
        if (done == date_pid) {
            if (WIFEXITED(status) && WEXITSTATUS(status) == 0 && !date_out.empty()) {
                date = "{\"v\":1,\"guest_date\":" + jstr(date_out) + "}";
                broadcast("date", date);
            }
        } else if (now - date_started > kDateLimitNs) {
            // Too slow: kill its whole process group (anything it started too)
            // and skip this beat. The pid is cleared only once it is reaped.
            kill(-date_pid, SIGKILL);
            kill(date_pid, SIGKILL);
            close(date_fd);
            date_fd = -1;
            if (waitpid(date_pid, &status, WNOHANG) == date_pid) {
                date_pid = -1;
            } else {
                date_killed = true;
            }
            return;
        } else {
            return;
        }
        close(date_fd);
        date_fd = -1;
        date_pid = -1;
    }

    // Sent to a new /events client: hello, then the current state.
    std::string opening() const
    {
        // The fault goes before the aged copy's state, so a client that joins
        // after the aged copy stopped never sees STOPPED before its fault.
        std::string s = frame("hello", hello);
        if (!twins[0].frame.empty()) s += frame("twin", twins[0].frame);
        if (!fault_sent.empty()) s += frame("fault", fault_sent);
        if (!twins[1].frame.empty()) s += frame("twin", twins[1].frame);
        if (!date.empty()) s += frame("date", date);
        if (!watchdog.empty()) s += frame("watchdog", "{\"v\":1,\"state\":\"" + watchdog + "\"}");
        return s;
    }

    std::string snapshot() const
    {
        std::string s = "{\"v\":1,\"hello\":" + hello + ",\"twins\":[";
        bool first = true;
        for (const Twin &t : twins)
            if (!t.frame.empty()) {
                s += (first ? "" : ",") + t.frame;
                first = false;
            }
        s += "],\"fault\":" + (fault_sent.empty() ? std::string("null") : fault_sent);
        s += ",\"date\":" + (date.empty() ? std::string("null") : date);
        s += ",\"watchdog\":" +
             (watchdog.empty() ? std::string("null") : "{\"v\":1,\"state\":\"" + watchdog + "\"}");
        return s + "}";
    }
};

Bench bench;

const char *kHeaders = "Cache-Control: no-store\r\nAccess-Control-Allow-Origin: *\r\nConnection: close\r\n";

// --- POST /swap-fixed (the F key) ------------------------------------------

Helper swapper;
Client *swap_client = nullptr; // the request the running warpctl answers, if it is still connected

// The value of header `name` (lower case) in the request head, or false.
bool header_value(const std::string &head, const char *name, std::string &value)
{
    std::size_t pos = head.find("\r\n");
    while (pos != std::string::npos && pos + 2 < head.size()) {
        std::size_t start = pos + 2, eol = head.find("\r\n", start);
        std::string line = head.substr(start, (eol == std::string::npos ? head.size() : eol) - start);
        std::size_t colon = line.find(':');
        std::string key = line.substr(0, colon);
        for (char &ch : key) ch = static_cast<char>(std::tolower(static_cast<unsigned char>(ch)));
        if (colon != std::string::npos && key == name) {
            std::size_t v = line.find_first_not_of(" \t", colon + 1);
            value = v == std::string::npos ? std::string() : line.substr(v);
            while (!value.empty() && (value.back() == ' ' || value.back() == '\t')) value.pop_back();
            return true;
        }
        pos = eol;
    }
    return false;
}

std::string swap_token; // empty: no token configured, F is refused

// Reads the token file; returns "" (and says why on stderr) unless it is a
// regular file of the bridge's own user, unreadable by anyone else, holding at
// least 32 characters of hex.
std::string load_swap_token(const std::string &path)
{
    if (path.empty()) return {};
    int fd = open(path.c_str(), O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    struct stat st;
    std::string token;
    if (fd >= 0 && fstat(fd, &st) == 0 && S_ISREG(st.st_mode) && st.st_uid == geteuid() &&
        (st.st_mode & 077) == 0) {
        char buf[129];
        ssize_t n = read(fd, buf, sizeof buf - 1);
        if (n > 0) token.assign(buf, static_cast<std::size_t>(n));
        while (!token.empty() && (token.back() == '\n' || token.back() == '\r')) token.pop_back();
        if (token.size() < 32 || token.find_first_not_of("0123456789abcdef") != std::string::npos) token.clear();
    }
    if (fd >= 0) close(fd);
    std::fprintf(stderr, "lnbridge: swap token %s\n", token.empty() ? "NOT loaded: F is refused" : "loaded");
    return token;
}

// Equal strings in time that does not depend on where they differ.
bool same_token(const std::string &a, const std::string &b)
{
    unsigned char diff = a.size() == b.size() ? 0 : 1;
    std::size_t n = std::max(a.size(), b.size());
    for (std::size_t i = 0; i < n; i++)
        diff |= static_cast<unsigned char>((i < a.size() ? a[i] : 0) ^ (i < b.size() ? b[i] : 0));
    return diff == 0;
}

// A page on this Mac (http://127.0.0.1 or http://localhost, any port) may
// press F. Any other page open in a browser on the Mac may not; the public
// site never sends F.
bool allowed_origin(const std::string &origin)
{
    for (const char *host : {"http://127.0.0.1", "http://localhost"}) {
        std::size_t n = std::strlen(host);
        if (origin.compare(0, n, host) != 0) continue;
        if (origin.size() == n) return true;
        if (origin[n] == ':' && origin.size() > n + 1 &&
            origin.find_first_not_of("0123456789", n + 1) == std::string::npos)
            return true;
    }
    return false;
}

void answer(Client &c, const char *status, const std::string &body)
{
    queue(c, std::string("HTTP/1.1 ") + status + "\r\nContent-Type: application/json\r\nContent-Length: " +
                 std::to_string(body.size()) + "\r\n" + kHeaders + "\r\n" + body);
    c.closing = true;
}

void start_swap(Client &c, const std::string &head)
{
    std::string origin, length, token;
    if (header_value(head, "content-length", length) && length != "0") {
        answer(c, "400 Bad Request", "{\"v\":1,\"error\":\"POST /swap-fixed takes no body\"}");
        return;
    }
    // Both conditions, always: the host's forward, and the bench's token.
    bool from_host = c.peer == opt.swap_peer;
    bool has_token = header_value(head, "x-swap-token", token) && !swap_token.empty() && same_token(token, swap_token);
    if (!from_host || !has_token) {
        answer(c, "403 Forbidden", from_host ? "{\"v\":1,\"error\":\"a missing or wrong swap token\"}"
                                             : "{\"v\":1,\"error\":\"only the host's forward may press F\"}");
        return;
    }
    if (header_value(head, "origin", origin) && !allowed_origin(origin)) {
        answer(c, "403 Forbidden", "{\"v\":1,\"error\":\"this page may not press F\"}");
        return;
    }
    if (swapper.running()) {
        answer(c, "409 Conflict", "{\"v\":1,\"error\":\"a swap request is already running\"}");
        return;
    }
    std::string ctl = opt.warpctl.empty() ? opt.bench + "/bin/warpctl" : opt.warpctl;
    // warpctl gives the reason for a refusal on stderr, and the answer carries it.
    if (!swapper.start({ctl, "swap-fixed"}, now_ns(), true)) {
        answer(c, "500 Internal Server Error", "{\"v\":1,\"error\":\"could not start warpctl\"}");
        return;
    }
    c.swap_pending = true;
    swap_client = &c;
}

// OPTIONS /swap-fixed: a browser's CORS preflight. The panel's fetch() carries
// the token in a header, so the browser asks first and sends F only after a
// 2xx answer that names its page and allows that header. The answer names the
// page itself (never "*") and only for a page on this Mac reaching the bridge
// through the host's forward; anything else gets 403 with no CORS header, and
// the browser never sends the POST. A preflight carries no token and runs
// nothing: the POST is still checked in full by start_swap().
void answer_preflight(Client &c, const std::string &head)
{
    std::string origin, method;
    bool ok = c.peer == opt.swap_peer && header_value(head, "origin", origin) && allowed_origin(origin) &&
              header_value(head, "access-control-request-method", method) && method == "POST";
    // Built by appending, as answer() does: the QNX toolchain's GCC flags a
    // literal + std::string (an insert at the front) under -Warray-bounds.
    std::string reply;
    if (!ok) {
        std::string body = "{\"v\":1,\"error\":\"this page may not press F\"}";
        reply = "HTTP/1.1 403 Forbidden\r\nContent-Type: application/json\r\nContent-Length: ";
        reply += std::to_string(body.size());
        reply += "\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n";
        reply += body;
    } else {
        reply = "HTTP/1.1 204 No Content\r\nAccess-Control-Allow-Origin: ";
        reply += origin;
        reply += "\r\nAccess-Control-Allow-Methods: POST\r\nAccess-Control-Allow-Headers: X-Swap-Token\r\n"
                 "Vary: Origin\r\nCache-Control: no-store\r\nConnection: close\r\nContent-Length: 0\r\n\r\n";
    }
    queue(c, reply);
    c.closing = true;
}

// warpctl exits 0 when warpd recorded the swap, 1 when it refused, 86 when no
// aged run is open (no warpd to ask).
void finish_swap(int status)
{
    std::string text = swapper.out;
    while (!text.empty() && text.back() == '\n') text.pop_back();
    std::fprintf(stderr, "lnbridge: swap-fixed: warpctl exit %d: %s\n", status, text.c_str());
    if (swap_client == nullptr) return;
    const char *line = status == 0 ? "200 OK" : status == 1 ? "409 Conflict" : status == 86 ? "503 Service Unavailable"
                                                                                           : "500 Internal Server Error";
    std::string body = "{\"v\":1,\"swap\":\"fixed\",\"warpctl_exit\":";
    body += std::to_string(status);
    body += ",\"message\":";
    body += jstr(text);
    body += "}";
    answer(*swap_client, line, body);
    swap_client->swap_pending = false;
    swap_client = nullptr;
}

void handle_request(Client &c)
{
    std::size_t end = c.in.find("\r\n\r\n");
    if (end == std::string::npos) {
        if (c.in.size() > 8192) c.closing = true;
        return;
    }
    std::string line = c.in.substr(0, c.in.find("\r\n"));
    if (c.rejected) {
        queue(c, std::string("HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\n") + kHeaders + "\r\n");
        c.closing = true;
        return;
    }
    // The request line must be exactly "GET <path> HTTP/1.0|1.1"; anything else is 400.
    std::size_t sp1 = line.find(' '), sp2 = sp1 == std::string::npos ? sp1 : line.find(' ', sp1 + 1);
    std::string method = line.substr(0, sp1);
    std::string path = sp2 == std::string::npos ? std::string() : line.substr(sp1 + 1, sp2 - sp1 - 1);
    std::string version = sp2 == std::string::npos ? std::string() : line.substr(sp2 + 1);
    // The one POST is the F key, and the one OPTIONS is the browser's preflight
    // for it; either anywhere else is malformed, as before.
    bool swap = method == "POST" && path.substr(0, path.find('?')) == "/swap-fixed";
    bool preflight = method == "OPTIONS" && path.substr(0, path.find('?')) == "/swap-fixed";
    if ((method != "GET" && !swap && !preflight) || path.empty() || path[0] != '/' ||
        (version != "HTTP/1.1" && version != "HTTP/1.0")) {
        queue(c, std::string("HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n") + kHeaders + "\r\n");
        c.closing = true;
        return;
    }
    // Every header line must be "name: value"; a line without a colon is 400.
    for (std::size_t pos = line.size() + 2; pos < end;) {
        std::size_t eol = c.in.find("\r\n", pos);
        if (eol == std::string::npos || eol > end) eol = end;
        if (c.in.find(':', pos) >= eol) {
            queue(c, std::string("HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n") + kHeaders + "\r\n");
            c.in.clear();
            c.closing = true;
            return;
        }
        pos = eol + 2;
    }
    std::string head = c.in.substr(0, end + 2);
    c.in.clear();
    path = path.substr(0, path.find('?'));
    if (swap) {
        start_swap(c, head);
        return;
    }
    if (preflight) {
        answer_preflight(c, head);
        return;
    }
    if (path == "/events") {
        c.streaming = true;
        queue(c, std::string("HTTP/1.1 200 OK\r\nContent-Type: text/event-stream; charset=utf-8\r\n") + kHeaders + "\r\n");
        queue(c, bench.opening());
    } else if (path == "/snapshot.json") {
        std::string body = bench.snapshot();
        queue(c, std::string("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: ") +
                     std::to_string(body.size()) + "\r\n" + kHeaders + "\r\n" + body);
        c.closing = true;
    } else {
        queue(c, std::string("HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n") + kHeaders + "\r\n");
        c.closing = true;
    }
}

Options parse(int argc, char **argv)
{
    Options o;
    for (int i = 1; i < argc; i++) {
        std::string a = argv[i];
        if (i + 1 >= argc) usage();
        const char *v = argv[++i];
        if (a == "--bench") {
            o.bench = v;
            continue;
        }
        if (a == "--twin-exe") {
            o.twin_exe = v;
            continue;
        }
        if (a == "--swap-peer") {
            o.swap_peer = v;
            continue;
        }
        if (a == "--swap-token-file") {
            if (v[0] != '/') usage();
            o.swap_token_file = v;
            continue;
        }
        if (a == "--warpctl" || a == "--forecast-helper" || a == "--python") {
            if (a != "--python" && v[0] != '/') usage();
            (a == "--warpctl" ? o.warpctl : a == "--python" ? o.python : o.forecast_helper) = v;
            continue;
        }
        if (a == "--date-command") {
            if (v[0] != '/') usage();
            o.date_command = v;
            continue;
        }
        if (a == "--shm-prefix") {
            if (v[0] != '/' || std::strlen(v) > 24) usage();
            o.shm_prefix = v;
            continue;
        }
        char *end = nullptr;
        unsigned long n = std::strtoul(v, &end, a == "--runmask" ? 16 : 10);
        if (end == v || *end != '\0') usage();
        if (a == "--port" && n >= 1 && n <= 65535) o.port = static_cast<int>(n);
        else if (a == "--prio" && n >= 1 && n <= 63) o.priority = static_cast<int>(n);
        else if (a == "--runmask" && n != 0 && n <= 0xffffffffUL) o.runmask = static_cast<unsigned>(n);
        else if (a == "--max-clients" && n >= 1 && n <= 64) o.max_clients = n;
        else if (a == "--request-deadline-ms" && n >= 10 && n <= 60000) o.request_deadline_ms = n;
        else if (a == "--forecast-cutoff-day" && n >= 1 && n <= 365) o.forecast_cutoff_day = static_cast<unsigned>(n);
        else usage();
    }
    return o;
}

} // namespace

int main(int argc, char **argv)
{
    opt = parse(argc, argv);
    signal(SIGPIPE, SIG_IGN);
#ifdef __QNXNTO__
    if (ThreadCtl(_NTO_TCTL_RUNMASK, reinterpret_cast<void *>(static_cast<std::uintptr_t>(opt.runmask))) == -1)
        die("ThreadCtl(_NTO_TCTL_RUNMASK)");
    struct sched_param sp;
    std::memset(&sp, 0, sizeof sp);
    sp.sched_priority = opt.priority;
    if (int e = pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp); e != 0) {
        errno = e;
        die("pthread_setschedparam");
    }
#endif // a host build (tests/host/test_lnbridge.py) keeps the default scheduling
    swap_token = load_swap_token(opt.swap_token_file);
    bench.twins[0].starts = opt.bench + "/rt.starts";
    bench.twins[1].starts = opt.bench + "/aged.starts";
    bench.twins[0].shm = opt.shm_prefix + "-rt";
    bench.twins[1].shm = opt.shm_prefix + "-aged";
    bench.hello = "{\"v\":1,\"boot_id\":" + jstr(boot_id()) + ",\"guest_uname\":" + jstr(run_text("/usr/bin/uname -a")) + "}";

    // INADDR_ANY: the guest's only network is QEMU user networking, whose one
    // way in is the host forward 127.0.0.1:8091 -> guest 8080 on the Mac.
    // The two endpoints are read-only GETs.
    int ls = socket(AF_INET, SOCK_STREAM, 0);
    if (ls < 0) die("socket");
    fcntl(ls, F_SETFD, FD_CLOEXEC); // no child (the date helper) ever holds the port
    int one = 1;
    setsockopt(ls, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    struct sockaddr_in addr;
    std::memset(&addr, 0, sizeof addr);
    addr.sin_family = AF_INET;
    addr.sin_port = htons(static_cast<std::uint16_t>(opt.port));
    addr.sin_addr.s_addr = htonl(INADDR_ANY);
    if (bind(ls, reinterpret_cast<sockaddr *>(&addr), sizeof addr) != 0) die("bind");
    if (listen(ls, 8) != 0) die("listen");
    fcntl(ls, F_SETFL, fcntl(ls, F_GETFL) | O_NONBLOCK);
    std::fprintf(stderr, "lnbridge: ready port=%d prio=%d runmask=0x%x bench=%s\n", opt.port, opt.priority,
                 opt.runmask, opt.bench.c_str());

    std::uint64_t next_sample = now_ns(), next_heartbeat = next_sample, next_date = next_sample;
    for (;;) {
        std::uint64_t now = now_ns();
        if (now >= next_sample) {
            bench.sample(now);
            next_sample = now + kSampleNs;
        }
        if (now >= next_date) {
            bench.tick_date(now);
            next_date = now + kDateNs;
        }
        if (now >= next_heartbeat) {
            broadcast("heartbeat", "{\"v\":1}");
            next_heartbeat = now + kHeartbeatNs;
        }
        std::vector<pollfd> fds;
        fds.push_back({ls, POLLIN, 0});
        for (auto &c : clients)
            fds.push_back({c->fd, static_cast<short>(POLLIN | (c->out.empty() ? 0 : POLLOUT)), 0});
        std::uint64_t wake = std::min({next_sample, next_heartbeat, next_date});
        int ms = wake > now ? static_cast<int>((wake - now) / 1'000'000) + 1 : 0;
        if (poll(fds.data(), fds.size(), ms) < 0 && errno != EINTR) die("poll");
        bench.service_date(now_ns());
        if (swapper.running()) {
            int status = 0;
            if (swapper.service(now_ns(), kSwapLimitNs, &status)) finish_swap(status);
        }
        // A request not complete by its deadline is dropped before any more of
        // its bytes are read, so late bytes can never earn a reply.
        std::uint64_t deadline_ns = opt.request_deadline_ms * 1'000'000ULL;
        for (auto &c : clients)
            if (!c->streaming && !c->closing && !c->swap_pending && now_ns() - c->accepted_ns > deadline_ns) {
                c->closing = true;
                c->out.clear();
            }
        if (fds[0].revents & POLLIN) {
            int fd, accepted = 0;
            // At most kAcceptsPerPass new connections per pass, so a busy
            // listener cannot starve the clients already connected.
            struct sockaddr_in from;
            socklen_t from_len = sizeof from;
            while (accepted < kAcceptsPerPass &&
                   (fd = accept(ls, reinterpret_cast<sockaddr *>(&from), &from_len)) >= 0) {
                accepted++;
                char peer[INET_ADDRSTRLEN] = "";
                if (from.sin_family == AF_INET) inet_ntop(AF_INET, &from.sin_addr, peer, sizeof peer);
                from_len = sizeof from;
                // Past --max-clients a connection is answered 503 once its request is
                // in, or dropped at the deadline; past twice that it is closed at once.
                std::size_t active = static_cast<std::size_t>(
                    std::count_if(clients.begin(), clients.end(), [](const auto &c) { return !c->rejected; }));
                if (clients.size() >= 2 * opt.max_clients) {
                    close(fd);
                    continue;
                }
                fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) | O_NONBLOCK);
                fcntl(fd, F_SETFD, FD_CLOEXEC);
                clients.push_back(std::make_unique<Client>(Client{fd, now_ns(), {}, {}, false, false, false, false, peer}));
                clients.back()->rejected = active >= opt.max_clients;
            }
        }
        for (std::size_t i = 1; i < fds.size() && i - 1 < clients.size(); i++) {
            Client &c = *clients[i - 1];
            if (fds[i].revents & (POLLERR | POLLHUP | POLLNVAL)) {
                c.closing = true;
                c.out.clear();
            }
            if ((fds[i].revents & POLLIN) && !c.closing) {
                // The deadline is checked again at every read, so a request
                // that completes after it never gets an answer.
                if (!c.streaming && !c.swap_pending && now_ns() - c.accepted_ns > deadline_ns) {
                    c.closing = true;
                    c.out.clear();
                    continue;
                }
                char buf[4096];
                ssize_t n = read(c.fd, buf, sizeof buf);
                if (n <= 0) {
                    c.closing = true;
                    c.out.clear();
                } else if (!c.streaming && !c.swap_pending) {
                    c.in.append(buf, static_cast<std::size_t>(n));
                    handle_request(c);
                }
            }
        }
        for (auto &c : clients) {
            while (!c->out.empty()) {
                ssize_t n = write(c->fd, c->out.data(), c->out.size());
                if (n <= 0) {
                    if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) break;
                    c->closing = true;
                    c->out.clear();
                    break;
                }
                c->out.erase(0, static_cast<std::size_t>(n));
            }
        }
        for (std::size_t i = 0; i < clients.size();) {
            if (clients[i]->closing && clients[i]->out.empty()) {
                if (clients[i].get() == swap_client) swap_client = nullptr;
                close(clients[i]->fd);
                clients.erase(clients.begin() + static_cast<long>(i));
            } else {
                i++;
            }
        }
    }
}
