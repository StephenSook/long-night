// longnight check: exit 0 only when this boot is a good Long Night boot.
//
// Run as root on the guest (it starts a private warpd, which attaches a path
// name). Four checks, in this order; the first that fails sets the exit code:
//
//   image     /proc/boot/ln-image.txt (written by tools/build_ifs_ln.py) lists
//             every file our image added to /proc/boot with its SHA-256; each
//             file is there and matches. ELF files are hashed with their
//             program headers' p_paddr zeroed, because mkifs writes each file's
//             place in the image there. On the stock quickstart image there is
//             no manifest, so the check fails.                         exit 10
//   warp      /dev/warp exists: the boot bench's clock server is up.  exit 11
//   wait      one supported wait, end to end: a private warpd from
//             /proc/boot (--path /dev/warp-check --admit-only <this pid>)
//             admits this process, which says hello, maps the read-only clock
//             page and parks for 60 s of virtual time. warpd must answer the
//             park at exactly +60 s, and the page must say the same. exit 13
//   threads   the thread-state self-test: one of our threads REPLY-blocked on
//             our own channel and one in a condvar wait with a kernel timeout
//             must read back that way through DCMD_PROC_TIDSTATUS, the call
//             warpd's quiescence check rests on.                      exit 12
//
// Every check is bounded: a check still running after 120 s of real time
// ends the program with exit 14 (a process alarm, not a kernel timeout on the
// park, which warpd would count as an escaped wait). Exit 0 prints PASS; 2 is
// a usage error. Every line names our own software
// and its states; nothing here measures QNX (licence 4.6(i)).
//
// Usage: longnight check [--manifest PATH] [--warpd PATH]
// Prototype, not for real-world use.

#include <cerrno>
#include <cinttypes>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

#include <devctl.h>
#include <fcntl.h>
#include <pthread.h>
#include <spawn.h>
#include <sys/mman.h>
#include <sys/neutrino.h>
#include <sys/procfs.h>
#include <sys/states.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#include "../include/warp_proto.h"
#include "../warpd/sha256.hpp"

extern char **environ;

namespace {

constexpr int kImage = 10, kWarp = 11, kThreads = 12, kWait = 13, kTimeout = 14;
constexpr std::uint64_t kSecond = 1'000'000'000ULL;
const char *kCheckPath = "/dev/warp-check";

void on_alarm(int)
{
    static const char msg[] = "longnight check: FAIL timeout: a check did not finish within 120 s\n";
    (void)write(STDOUT_FILENO, msg, sizeof msg - 1);
    _exit(kTimeout);
}

int fail(int code, const char *stage, const std::string &why)
{
    std::printf("longnight check: FAIL %s: %s\n", stage, why.c_str());
    return code;
}

// SHA-256 of a file, with ELF64 program headers' p_paddr zeroed.
bool file_hash(const std::string &path, std::string &hex)
{
    std::ifstream in(path, std::ios::binary);
    if (!in) return false;
    std::string b((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    if (b.size() >= 64 && b.compare(0, 4, "\x7f" "ELF") == 0 && b[4] == 2) {
        std::uint64_t phoff = 0;
        std::uint16_t phentsize = 0, phnum = 0;
        std::memcpy(&phoff, b.data() + 32, 8);
        std::memcpy(&phentsize, b.data() + 54, 2);
        std::memcpy(&phnum, b.data() + 56, 2);
        for (std::uint16_t k = 0; k < phnum; k++) {
            std::uint64_t at = phoff + static_cast<std::uint64_t>(k) * phentsize + 24;
            if (at + 8 > b.size()) return false;
            std::memset(b.data() + at, 0, 8);
        }
    }
    Sha256 h;
    h.update(b.data(), b.size());
    hex = h.hex();
    return true;
}

int check_image(const std::string &manifest)
{
    std::ifstream in(manifest);
    if (!in) return fail(kImage, "image", manifest + " is missing: this is not our boot image");
    std::string line, code;
    std::getline(in, line);
    if (line != "longnight-image/1") return fail(kImage, "image", manifest + " is not a longnight-image/1 manifest");
    int files = 0;
    while (std::getline(in, line)) {
        std::istringstream words(line);
        std::string kind, name, want;
        words >> kind >> name >> want;
        if (kind == "code_sha") code = name;
        if (kind != "file") continue;
        std::string got;
        std::string path = "/proc/boot/" + name;
        if (!file_hash(path, got)) return fail(kImage, "image", path + " is missing");
        if (got != want) return fail(kImage, "image", path + " differs from the manifest");
        files++;
    }
    if (files == 0 || code.size() != 40) return fail(kImage, "image", "the manifest lists no files or no code_sha");
    std::printf("longnight check: image: ours (code %s, %d files match %s)\n", code.substr(0, 12).c_str(), files,
                manifest.c_str());
    return 0;
}

// --- one supported wait through a private warpd --------------------------------

int check_wait(const std::string &warpd)
{
    pid_t self = getpid();
    std::string admit = std::to_string(self);
    const char *argv[] = {warpd.c_str(), "--path", kCheckPath, "--admit-only", admit.c_str(), "--exit-when-empty",
                          "--prio", "10", nullptr};
    pid_t child = -1;
    if (int e = posix_spawn(&child, warpd.c_str(), nullptr, nullptr, const_cast<char *const *>(argv), environ); e)
        return fail(kWait, "wait", std::string("cannot start ") + warpd + ": " + std::strerror(e));
    struct stat st;
    for (int i = 0; i < 100 && stat(kCheckPath, &st) != 0; i++) usleep(100000);
    int fd = open(kCheckPath, O_RDWR | O_CLOEXEC);
    if (fd < 0) {
        kill(child, SIGTERM);
        waitpid(child, nullptr, 0);
        return fail(kWait, "wait", std::string("the private warpd never attached ") + kCheckPath);
    }
    union warp_msg m;
    std::memset(&m, 0, sizeof m);
    m.hello.version = WARP_PROTO_VERSION;
    m.hello.slot_hint = -1;
    std::string problem;
    const warp_page *page = nullptr;
    if (int r = devctl(fd, DCMD_WARP_HELLO, &m, sizeof m, nullptr); r != EOK) {
        problem = std::string("hello refused: ") + std::strerror(r);
    } else {
        int pfd = shm_open_handle(m.hello.page, O_RDONLY);
        void *p = pfd < 0 ? MAP_FAILED : mmap(nullptr, sizeof(warp_page), PROT_READ, MAP_SHARED, pfd, 0);
        if (pfd >= 0) close(pfd);
        if (p == MAP_FAILED) problem = "cannot map the clock page";
        else page = static_cast<const warp_page *>(p);
    }
    std::uint64_t asked = 0, woke = 0, on_page = 0;
    if (problem.empty()) {
        asked = page->elapsed_ns + 60 * kSecond;
        std::memset(&m, 0, sizeof m);
        m.park.deadline_ns = asked;
        if (int r = devctl(fd, DCMD_WARP_PARK, &m, sizeof m, nullptr); r != EOK)
            problem = std::string("park failed: ") + std::strerror(r);
        woke = m.park.now_ns;
        on_page = page->elapsed_ns;
        if (problem.empty() && (woke != asked || on_page != asked))
            problem = "warpd answered at " + std::to_string(woke) + " ns, the page says " + std::to_string(on_page) +
                      ", want " + std::to_string(asked);
    }
    close(fd); // warpd ends on its own once its one member has left
    int status = 0;
    pid_t ended = 0;
    for (int i = 0; i < 100 && (ended = waitpid(child, &status, WNOHANG)) == 0; i++) usleep(100000);
    std::string server; // what was wrong with how the private warpd ended
    if (ended == 0) {
        kill(child, SIGTERM);
        waitpid(child, &status, 0);
        server = "the private warpd did not end after its member left";
    } else if (ended != child) {
        server = std::string("waitpid on the private warpd: ") + std::strerror(errno);
    } else if (WIFSIGNALED(status)) {
        server = "the private warpd was ended by signal " + std::to_string(WTERMSIG(status));
    } else if (!WIFEXITED(status) || WEXITSTATUS(status) != 0) {
        server = "the private warpd exited " + std::to_string(WEXITSTATUS(status)) + ", want 0";
    }
    if (problem.empty()) problem = server;
    if (!problem.empty()) return fail(kWait, "wait", problem);
    std::printf("longnight check: wait: a private warpd parked this process and answered at exactly +60 s of "
                "virtual time (%" PRIu64 " ns)\n", woke);
    return 0;
}

// --- the thread-state self-test ---------------------------------------------

pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
pthread_cond_t cv = PTHREAD_COND_INITIALIZER;
bool waiting = false, go = false;
int chid = -1;

void *park(void *)
{
    int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    if (coid == -1) return nullptr;
    char b = 0;
    MsgSend(coid, &b, sizeof b, nullptr, 0);
    ConnectDetach(coid);
    return nullptr;
}

void *timed(void *)
{
    struct timespec until;
    clock_gettime(CLOCK_REALTIME, &until);
    until.tv_sec += 600;
    pthread_mutex_lock(&mu);
    waiting = true;
    while (!go) pthread_cond_timedwait(&cv, &mu, &until);
    pthread_mutex_unlock(&mu);
    return nullptr;
}

// "" when the thread reads back in state with the timeout flag as given.
std::string expect(int fd, pthread_t tid, unsigned state, bool timeout, pid_t on_pid)
{
    procfs_status s;
    for (int i = 0; i < 50; i++) {
        std::memset(&s, 0, sizeof s);
        s.tid = static_cast<int>(tid);
        if (int r = devctl(fd, DCMD_PROC_TIDSTATUS, &s, sizeof s, nullptr); r != EOK)
            return std::string("read failed: ") + std::strerror(r);
        if (s.tid == static_cast<int>(tid) && s.state == state && ((s.timeout & _NTO_TIMEOUT_ACTIVE) != 0) == timeout &&
            (on_pid == 0 || s.blocked.connect.pid == on_pid))
            return "";
        usleep(1000);
    }
    return "thread " + std::to_string(s.tid) + " read as state " + std::to_string(s.state);
}

int check_threads()
{
    char path[64];
    std::snprintf(path, sizeof path, "/proc/%d/ctl", static_cast<int>(getpid()));
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return fail(kThreads, "threads", std::string("open own ctl: ") + std::strerror(errno));
    chid = ChannelCreate(_NTO_CHF_PRIVATE);
    if (chid == -1) {
        close(fd);
        return fail(kThreads, "threads", std::string("ChannelCreate: ") + std::strerror(errno));
    }
    pthread_t tp, tt;
    std::string problem;
    bool have_p = pthread_create(&tp, nullptr, park, nullptr) == 0;
    bool have_t = pthread_create(&tt, nullptr, timed, nullptr) == 0;
    if (!have_p || !have_t) problem = "pthread_create failed";
    char b;
    struct _msg_info info;
    rcvid_t rcvid = have_p ? MsgReceive(chid, &b, sizeof b, &info) : -1;
    if (problem.empty() && rcvid <= 0) problem = "MsgReceive did not get the message";
    for (int i = 0; problem.empty(); i++) {
        pthread_mutex_lock(&mu);
        bool w = waiting;
        pthread_mutex_unlock(&mu);
        if (w) break;
        if (i == 2000) problem = "the condvar thread never waited";
        usleep(1000);
    }
    if (problem.empty()) {
        problem = expect(fd, tp, STATE_REPLY, false, getpid());
        if (!problem.empty()) problem = "REPLY-blocked thread: " + problem;
    }
    if (problem.empty()) {
        problem = expect(fd, tt, STATE_CONDVAR, true, 0);
        if (!problem.empty()) problem = "condvar thread with a timeout: " + problem;
    }
    if (rcvid > 0) MsgReply(rcvid, 0, nullptr, 0);
    pthread_mutex_lock(&mu);
    go = true;
    pthread_cond_broadcast(&cv);
    pthread_mutex_unlock(&mu);
    if (have_p) pthread_join(tp, nullptr);
    if (have_t) pthread_join(tt, nullptr);
    ChannelDestroy(chid);
    close(fd);
    if (!problem.empty()) return fail(kThreads, "threads", problem);
    std::printf("longnight check: threads: REPLY-blocked on our own channel and a condvar wait with a kernel "
                "timeout read back right through DCMD_PROC_TIDSTATUS\n");
    return 0;
}

} // namespace

int main(int argc, char **argv)
{
    std::string manifest = "/proc/boot/ln-image.txt", warpd = "/proc/boot/warpd";
    if (argc < 2 || std::strcmp(argv[1], "check") != 0) {
        std::fprintf(stderr, "usage: longnight check [--manifest PATH] [--warpd PATH]\n");
        return 2;
    }
    for (int i = 2; i < argc; i++) {
        if (i + 1 < argc && std::strcmp(argv[i], "--manifest") == 0) manifest = argv[++i];
        else if (i + 1 < argc && std::strcmp(argv[i], "--warpd") == 0) warpd = argv[++i];
        else {
            std::fprintf(stderr, "usage: longnight check [--manifest PATH] [--warpd PATH]\n");
            return 2;
        }
    }
    std::setvbuf(stdout, nullptr, _IOLBF, 0);
    std::signal(SIGALRM, on_alarm);
    alarm(120);
    if (int r = check_image(manifest)) return r;
    struct stat st;
    if (stat(WARP_PATH, &st) != 0) return fail(kWarp, "warp", "/dev/warp is missing: the boot bench's warpd is not up");
    std::printf("longnight check: warp: /dev/warp is up (the boot bench's clock server)\n");
    // One thread here, so the private warpd's quiescence check sees a single
    // thread parked on it; the self-test starts its threads afterwards.
    if (int r = check_wait(warpd)) return r;
    if (int r = check_threads()) return r;
    std::printf("longnight check: PASS\n");
    return 0;
}
