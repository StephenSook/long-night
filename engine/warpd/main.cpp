// warpd: the /dev/warp resource manager, the virtual clock authority for one
// group of member processes.
//
// - Members load libwarp.so with LD_PRELOAD. Each process says hello once and
//   gets a read-only mapping of the clock page (shm_create_handle, O_RDONLY).
//   With --admit-only PID, only that one process may say hello; any other
//   process, its own children included, is refused, so it cannot join or log.
//   warpd holds that process's procfs handle from startup: the handle follows
//   the process through exec and fails once it has exited, and then admission
//   closes for good, so a later process given the same pid number never joins.
// - A timed wait becomes a devctl(DCMD_WARP_PARK) that warpd does not answer
//   at once: the sender stays REPLY-blocked and warpd keeps its rcvid in a
//   min-heap of virtual deadlines (earliest first, ties broken by logical
//   member slot, thread slot and timer id, never by the real clock).
// - warpd releases exactly one entry at a time, and only while the whole group
//   is quiescent: every thread of every member is either REPLY-blocked on a
//   park that warpd holds, or blocked with no kernel timeout armed. It asks the
//   kernel (devctl DCMD_PROC_TIDSTATUS on /proc/<pid>/ctl) instead of trusting
//   the members. A thread blocked with a real kernel timeout is an escape: the
//   group is not quiescent and warpd logs an `uncovered` event. The scan is
//   sound for single-thread members only; a second live thread voids the run.
// - Virtual timers deliver an event the member registered with
//   MsgRegisterEvent on its /dev/warp connection (MsgDeliverEvent).
// - Lines written to /dev/warp by a member become events in an append-only
//   longnight-evidence/1 log, stamped with the virtual instant of the write.
// - `cat /dev/warp` prints the current virtual time.
// - With --next-build FILE, `warpctl swap-fixed` (root, from outside the group)
//   records which ventd build the aged copy's next start runs. Nothing reaches
//   the running member; see on_swap().
//
// Development and test tool, prototype, not for real-world use.

#include <algorithm>
#include <cerrno>
#include <cctype>
#include <cinttypes>
#include <climits>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <fstream>
#include <map>
#include <queue>
#include <set>
#include <sstream>
#include <string>
#include <tuple>
#include <unordered_map>
#include <vector>

// Handlers receive the plain iofunc OCB.
#define RESMGR_OCB_T struct _iofunc_ocb

#include <devctl.h>
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <sys/dispatch.h>
#include <sys/iofunc.h>
#include <sys/mman.h>
#include <sys/neutrino.h>
#include <sys/procfs.h>
#include <sys/states.h>
#include <unistd.h>

#include "../include/ln_slog.h"
#include "../include/warp_proto.h"
#include "evlog.hpp"

namespace {

constexpr std::uint64_t kSecond = 1'000'000'000ULL;
constexpr std::uint64_t kDay = 86'400ULL * kSecond;

struct Options {
    const char *path = WARP_PATH;
    const char *log_path = nullptr;
    const char *header_path = nullptr;
    const char *next_build_path = nullptr; // with --next-build: where a swap request is recorded
    bool exit_when_empty = false;
    bool quiesce_check = true; // false only for the planted ORDER VIOLATION test
    bool allow_threads = false; // true only for development runs; see second_thread()
    bool selftest_fault = false; // test only: expect a wrong state so the reader self-test fails
    pid_t admit_pid = 0;        // with --admit-only: the one process that may join
    std::uint64_t mono_base_ns = kSecond;
    std::uint64_t real_base_ns = 1'798'761'600ULL * kSecond; // 2027-01-01T00:00:00Z
    int priority = 30;
    unsigned runmask = 0; // 0 leaves the runmask alone
    unsigned poll_us = 500;
    unsigned idle_poll_us = 20'000;
};

struct Member {
    pid_t pid = 0;
    std::uint32_t slot = 0;
    int ctl_fd = -1;
    iofunc_ocb_t *hello_ocb = nullptr;
};

enum DueKind : std::uint32_t { kTimer = 0, kPark = 1 };

struct Due {
    std::uint64_t deadline;
    std::uint32_t member;
    std::uint32_t kind;
    std::uint32_t tid;
    std::int32_t timer_id;
    std::uint64_t token;
};

struct DueLater {
    bool operator()(const Due &a, const Due &b) const
    {
        return std::tie(a.deadline, a.member, a.kind, a.tid, a.timer_id, a.token) >
               std::tie(b.deadline, b.member, b.kind, b.tid, b.timer_id, b.token);
    }
};

struct Park {
    rcvid_t rcvid;
    pid_t pid;
    std::int32_t tid;
    std::uint64_t deadline;
};

struct VTimer {
    pid_t pid = 0;
    std::uint32_t member = 0;
    rcvid_t rcvid = 0; // from the message that created it; used for MsgDeliverEvent
    struct sigevent event{};
    std::uint64_t expiry = 0; // absolute elapsed; 0 = disarmed
    std::uint64_t interval = 0;
    std::uint32_t overrun = 0;
    std::uint64_t token = 0; // generation of the live heap entry
};

Options opt;
evlog::Log elog;
warp_page *page = nullptr;
int page_fd = -1;
pid_t self_pid = 0;

std::map<pid_t, Member> members;                 // ordered: deterministic iteration
std::unordered_map<iofunc_ocb_t *, pid_t> hello_ocbs;
std::unordered_map<iofunc_ocb_t *, std::string> partial_lines;
std::priority_queue<Due, std::vector<Due>, DueLater> heap;
std::unordered_map<std::uint64_t, Park> parks;   // token -> park
std::set<std::pair<pid_t, std::int32_t>> parked; // (pid, tid) now held by warpd
std::map<std::pair<pid_t, std::int32_t>, VTimer> timers;
std::set<std::tuple<std::uint32_t, std::uint32_t, unsigned>> uncovered_seen;
std::uint64_t next_token = 1;
std::uint32_t next_slot = 0;
bool had_members = false;
int admit_fd = -1;             // with --admit-only: procfs handle on the admitted process
bool admission_closed = false; // set once that process is gone
bool poll_armed = false;
bool idle_poll_fired = false;
unsigned armed_us = 0;
timer_t poll_timer;
volatile std::sig_atomic_t stop_requested = 0;
bool finished = false;
std::uint64_t releases = 0;

resmgr_connect_funcs_t connect_funcs;
resmgr_io_funcs_t io_funcs;
iofunc_attr_t warp_attr;

std::uint64_t elapsed() { return page->elapsed_ns; }

// A virtual instant as a day rounded to six decimals, for slog2 and stderr
// lines: the same figure the panel's card and the evidence show (170.666667,
// not 170.666666). Integer arithmetic, rounding half up.
std::string vday(std::uint64_t e)
{
    constexpr std::uint64_t unit = kDay / 1'000'000; // ns in a millionth of a day
    std::uint64_t micro_days = e / unit + ((e % unit) * 2 >= unit ? 1 : 0);
    char b[48];
    std::snprintf(b, sizeof b, "%" PRIu64 ".%06" PRIu64, micro_days / 1'000'000, micro_days % 1'000'000);
    return b;
}

void set_elapsed(std::uint64_t ns)
{
    page->seq = page->seq + 1;
    __atomic_thread_fence(__ATOMIC_RELEASE);
    page->elapsed_ns = ns;
    __atomic_thread_fence(__ATOMIC_RELEASE);
    page->seq = page->seq + 1;
}


const char *state_name(unsigned s)
{
    static const char *n[] = {"DEAD", "RUNNING", "READY", "STOPPED", "SEND", "RECEIVE", "REPLY", "MQ_SEND",
                              "MQ_RECEIVE", "WAITPAGE", "SIGSUSPEND", "SIGWAITINFO", "NANOSLEEP", "MUTEX",
                              "CONDVAR", "JOIN", "INTR", "SEM", "WAITCTX", "RWLOCK_READ", "RWLOCK_WRITE",
                              "BARRIER", "PIPE"};
    return s < sizeof n / sizeof n[0] ? n[s] : "UNKNOWN";
}

void finish_and_exit(int code)
{
    if (!finished) {
        finished = true;
        const char *outcome = "NONE";
        if (elog.is_open()) {
            elog.finish(&outcome);
            elog.close_file();
        }
        page->alive = 0;
        // No scan or poll counts: polls come at a real-time interval, so either
        // count is a real duration. releases and elapsed_ns are virtual.
        std::fprintf(stderr, "warpd: done outcome=%s events=%" PRIu64 " releases=%" PRIu64 " elapsed_ns=%" PRIu64 "\n",
                     outcome, elog.events(), releases, elapsed());
        ln_slog("run ended: outcome %s, %" PRIu64 " events, at virtual day %s", outcome, elog.events(),
                vday(elapsed()).c_str());
    }
    std::exit(code);
}

// --- unblock requests -----------------------------------------------------

// True if the client behind rcvid has asked to be unblocked: a signal (for
// example one a virtual timer just delivered) or a cancellation arrived while
// it was parked. The kernel also queues an unblock pulse, but that pulse can
// still be waiting in the channel when warpd looks at the group.
bool unblock_requested(rcvid_t rcvid)
{
    struct _msg_info info;
    std::memset(&info, 0, sizeof info);
    if (MsgInfo(rcvid, &info) == -1) return true; // the client is gone: nothing to release
    return (info.flags & _NTO_MI_UNBLOCK_REQ) != 0;
}

// Answers every park whose client asked to be unblocked with EINTR, so a
// signal interrupts the park at the virtual instant it was raised, never at
// the park's own deadline.
void take_unblocks()
{
    for (auto it = parks.begin(); it != parks.end();) {
        if (!unblock_requested(it->second.rcvid)) {
            ++it;
            continue;
        }
        parked.erase({it->second.pid, it->second.tid});
        MsgError(it->second.rcvid, EINTR);
        it = parks.erase(it); // its heap entry goes stale
    }
}

const Park *park_of(pid_t pid, std::int32_t tid)
{
    for (auto &[token, p] : parks)
        if (p.pid == pid && p.tid == tid) return &p;
    return nullptr;
}

// --- quiescence -----------------------------------------------------------

// One thread: true if it cannot run until warpd or another member acts.
// A member thread blocked with a real kernel timeout: the wait runs on real
// time while virtual time stands still, so nothing after it can be trusted
// and the run is VOID. Logged once per thread and state.
void uncovered_wait(const Member &m, const procfs_status &st)
{
    unsigned s = st.state;
    if (!uncovered_seen.insert({m.slot, static_cast<std::uint32_t>(st.tid - 1), s}).second) return;
    char who[80];
    std::snprintf(who, sizeof who, "{\"member\":%" PRIu32 ",\"state\":", m.slot);
    std::string detail = who;
    evlog::escape_into(detail, state_name(s));
    std::snprintf(who, sizeof who, ",\"tid\":%d}", st.tid - 1);
    detail += who;
    elog.warpd_event(elapsed(), "uncovered", detail);
    ln_slog("uncovered: member slot %" PRIu32 " thread %d waited in %s with a real kernel timeout; the run is VOID",
            m.slot, st.tid - 1, state_name(s));
    if (!elog.voided())
        elog.void_run(elapsed(), "{\"reason\":\"a member thread waited with a real kernel timeout "
                                 "(uncovered)\"}");
}

// several_members: the group has more than one member, so only a park on
// warpd counts as quiet (see the comment above group_quiet).
bool thread_quiet(const Member &m, const procfs_status &st, bool several_members)
{
    unsigned s = st.state;
    if (s == STATE_DEAD) return true;
    switch (s) {
    case STATE_SEND:
    case STATE_REPLY:
    case STATE_NANOSLEEP:
    case STATE_RECEIVE:
    case STATE_MQ_SEND:
    case STATE_MQ_RECEIVE:
    case STATE_SIGSUSPEND:
    case STATE_SIGWAITINFO:
    case STATE_MUTEX:
    case STATE_CONDVAR:
    case STATE_JOIN:
    case STATE_INTR:
    case STATE_SEM:
    case STATE_RWLOCK_READ:
    case STATE_RWLOCK_WRITE:
    case STATE_BARRIER:
        break;
    default:
        return false; // RUNNING, READY, STOPPED, WAITPAGE, WAITCTX, PIPE
    }
    // Checked before any state counts as quiet, a park on warpd included: a
    // wait with a kernel timeout ends on real time.
    if (s == STATE_NANOSLEEP || (st.timeout & _NTO_TIMEOUT_ACTIVE) != 0) {
        uncovered_wait(m, st);
        return false;
    }
    if (s == STATE_SEND) return false; // still on its way to a server
    if (s == STATE_REPLY) {
        if (st.blocked.connect.pid != self_pid) return false;
        const Park *p = park_of(m.pid, st.tid);
        return p != nullptr && !unblock_requested(p->rcvid); // a pending unblock is not quiet
    }
    return !several_members;
}

// The scan reads one thread at a time. In a group of one single-thread member
// nothing in the group can wake that thread once it is read as blocked, so a
// quiet scan holds until warpd itself acts. Counted runs are single-member and
// single-thread: quiescence is proven for that case only, enforced by
// warp-run --one-thread (RLIMIT_NTHR=1), by warpd --admit-only, and by the
// runner and verifier refusing a log with a second member or thread.
//
// With several members, a member read as blocked on a semaphore, condvar,
// mutex or message queue can be woken by another member through a shared
// object, and that member can then block before the scan reads it. Every
// thread was read as blocked while one runs (tests/guest/planted_fixes.py
// pingpong). Only a park on warpd cannot be undone by another member, since
// warpd alone replies to it, so with more than one member the scan counts a
// thread as quiet only if it is parked on warpd (with no unblock pending) or
// has exited. The cost: in a group of several members, a member that stays
// blocked on another member's object, or waits for a virtual timer's signal or
// pulse instead of parking, is never quiet, so warpd never releases and the
// run does not finish. Such groups are for development only.
//
// With two threads in one member, one read as blocked can be woken
// by another that then blocks elsewhere, or exits, before it is read, so the
// scan cannot prove quiescence: a member seen with any thread but its first,
// live or exited and not yet joined, makes the run VOID unless
// --allow-threads (development runs only, never counted). So does a request
// (park, timer or log line) from any thread but the first, which shows a
// second thread even if no scan has caught it. A thread created, run and
// joined entirely between two reads leaves neither trace; counted runs close
// that gap by starting the member with warp-run --one-thread, which sets the
// kernel's per-process thread limit (RLIMIT_NTHR) to 1 so pthread_create
// fails (docs/ASSUMPTIONS.md, Engine limits).
void second_thread(const Member &m, std::int32_t tid, const char *why)
{
    if (opt.allow_threads || elog.voided()) return;
    char detail[240];
    std::snprintf(detail, sizeof detail,
                  "{\"member\":%" PRIu32 ",\"reason\":\"%s; quiescence is proven for single-thread members "
                  "only\",\"tid\":%d}",
                  m.slot, why, tid - 1);
    elog.void_run(elapsed(), detail);
}

void request_thread(const Member &m, std::int32_t tid)
{
    if (tid != 1) second_thread(m, tid, "a request came from a thread other than the member's first");
}

// One thread's status, read the way every scan reads members: the kernel
// fills in the first thread whose tid is at least st.tid. The reader self-test
// reads warpd's own threads through this same call.
int tid_status(int ctl_fd, procfs_status &st)
{
    return devctl(ctl_fd, DCMD_PROC_TIDSTATUS, &st, sizeof st, nullptr);
}

// Every thread of every member is read on every scan, even after one is found
// not quiet, so the thread count does not depend on which thread was busy.
bool group_quiet()
{
    bool quiet = true;
    for (auto &[pid, m] : members) {
        procfs_status st;
        std::memset(&st, 0, sizeof st);
        st.tid = 1;
        for (;;) {
            int r = tid_status(m.ctl_fd, st);
            if (r == ESRCH) break;
            if (r != EOK) { // process going away: wait for its close
                quiet = false;
                break;
            }
            if (st.tid != 1)
                second_thread(m, st.tid, st.state == STATE_DEAD ? "member has an exited thread other than its first"
                                                                : "member has more than one live thread");
            if (!thread_quiet(m, st, members.size() > 1)) quiet = false;
            st.tid++;
        }
    }
    return quiet;
}

// One real one-shot timer drives both polls; a shorter request replaces a
// longer pending one.
void arm_poll(unsigned us)
{
    if (poll_armed && armed_us <= us) return;
    armed_us = us;
    struct itimerspec its;
    std::memset(&its, 0, sizeof its);
    its.it_value.tv_sec = us / 1'000'000;
    its.it_value.tv_nsec = static_cast<long>(us % 1'000'000) * 1000;
    if (timer_settime(poll_timer, 0, &its, nullptr) == 0) poll_armed = true;
}

// --- releases -------------------------------------------------------------

void reply_park(rcvid_t rcvid, std::uint64_t deadline)
{
    struct {
        struct _io_devctl_reply o;
        union warp_msg d;
    } rep;
    std::memset(&rep, 0, sizeof rep);
    rep.o.ret_val = 0;
    rep.o.nbytes = sizeof rep.d;
    rep.d.park.deadline_ns = deadline;
    rep.d.park.now_ns = elapsed();
    MsgReply(rcvid, EOK, &rep, sizeof rep); // a client that died meanwhile gives ESRCH; nothing to do
}

void push_timer(std::pair<pid_t, std::int32_t> key, VTimer &t)
{
    t.token = next_token++;
    heap.push(Due{t.expiry, t.member, kTimer, 0, key.second, t.token});
}

bool stale(const Due &d)
{
    if (d.kind == kPark) return parks.count(d.token) == 0;
    for (auto &[key, t] : timers)
        if (t.member == d.member && key.second == d.timer_id && t.token == d.token && t.expiry == d.deadline)
            return false;
    return true;
}

// Releases at most one entry. Returns true if it released one.
bool release_one()
{
    take_unblocks(); // a timer released just before may have signalled a parked thread
    while (!heap.empty() && stale(heap.top())) heap.pop();
    if (heap.empty()) return false;
    if (opt.quiesce_check && !group_quiet()) {
        arm_poll(opt.poll_us);
        return false;
    }
    Due d = heap.top();
    heap.pop();
    if (d.deadline > elapsed()) set_elapsed(d.deadline);
    releases++;
    if (d.kind == kPark) {
        auto it = parks.find(d.token);
        Park p = it->second;
        parks.erase(it);
        parked.erase({p.pid, p.tid});
        reply_park(p.rcvid, p.deadline);
        return true;
    }
    for (auto &[key, t] : timers) {
        if (t.member != d.member || key.second != d.timer_id || t.token != d.token) continue;
        if (SIGEV_GET_TYPE(&t.event) != SIGEV_NONE && MsgDeliverEvent(t.rcvid, &t.event) == -1) {
            // If delivery fails the expiry is lost and the member never hears
            // its timer, so the run is VOID. On QNX 8.0 delivery through the
            // saved rcvid still works after the thread that armed the timer
            // has exited (tests/guest/planted_fixes.py deadtimer), so no
            // on-target test reaches this path; it guards failures we have
            // not produced.
            int e = errno;
            std::fprintf(stderr, "warpd: MsgDeliverEvent for timer %d failed: %s\n", key.second, std::strerror(e));
            if (!elog.voided()) {
                char head[96];
                std::snprintf(head, sizeof head, "{\"error\":");
                std::string detail = head;
                evlog::escape_into(detail, std::strerror(e));
                std::snprintf(head, sizeof head,
                              ",\"member\":%" PRIu32 ",\"reason\":\"virtual timer event could not be delivered\"}",
                              t.member);
                detail += head;
                elog.void_run(elapsed(), detail);
            }
        }
        if (t.interval) {
            t.expiry += t.interval;
            push_timer(key, t);
        } else {
            t.expiry = 0;
            t.token = 0;
        }
        break;
    }
    return true;
}

void try_release()
{
    // Serialized: after each release the group must be quiescent again before
    // the next, so a released thread always runs to its next block first.
    while (release_one()) {
    }
    // Nothing to release, but members are running: sample their states now
    // and then, so a wait that escaped libwarp (a real kernel timeout) is
    // logged as uncovered even when no park is pending. Sampling can miss an
    // escaped wait shorter than the idle interval. A quiescent idle group is
    // not polled.
    bool fired = idle_poll_fired;
    idle_poll_fired = false;
    if (!heap.empty() || members.empty() || !opt.quiesce_check) return;
    if (!fired || !group_quiet()) arm_poll(opt.idle_poll_us);
}

// --- reader self-test -------------------------------------------------------

// Quiescence rests on decoding procfs_status correctly on this kernel: the
// thread state, the pid a REPLY-blocked thread waits on, and the flag for an
// armed kernel timeout. Before /dev/warp exists, warpd blocks three of its own
// threads in known states and reads them back through tid_status():
//   park     REPLY-blocked on a warpd channel, as a member parked on warpd is
//            (a private channel: /dev/warp is not attached yet, and a thread
//            that opened it would become a member);
//   condvar  in pthread_cond_wait, with no timeout;
//   timed    in pthread_cond_timedwait, with a kernel timeout armed.
// If any reads back otherwise the run is VOID: a scan could not be trusted.
// --selftest-fault expects the park in SEND instead (tests only), to show the
// check can fail.
namespace selftest {
pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
pthread_cond_t cv = PTHREAD_COND_INITIALIZER;
int waiting = 0;
bool go = false;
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

void *wait_cv(void *arg)
{
    bool timed = arg != nullptr;
    struct timespec until;
    clock_gettime(CLOCK_REALTIME, &until);
    until.tv_sec += 600;
    pthread_mutex_lock(&mu);
    waiting++;
    while (!go) {
        if (timed) pthread_cond_timedwait(&cv, &mu, &until);
        else pthread_cond_wait(&cv, &mu);
    }
    pthread_mutex_unlock(&mu);
    return nullptr;
}

// Reads tid until its state and timeout flag match, a few times over in case
// of a spurious wakeup. Returns "" on a match, else what was read.
std::string expect(int fd, pthread_t tid, unsigned state, bool timeout, pid_t on_pid)
{
    procfs_status st;
    for (int i = 0; i < 50; i++) {
        std::memset(&st, 0, sizeof st);
        st.tid = static_cast<int>(tid);
        int r = tid_status(fd, st);
        if (r != EOK) return std::string("read failed: ") + std::strerror(r);
        bool ok = st.tid == static_cast<int>(tid) && st.state == state &&
                  ((st.timeout & _NTO_TIMEOUT_ACTIVE) != 0) == timeout &&
                  (on_pid == 0 || st.blocked.connect.pid == on_pid);
        if (ok) return "";
        struct timespec ms = {0, 1000000};
        nanosleep(&ms, nullptr);
    }
    char got[160];
    std::snprintf(got, sizeof got, "tid %d read as %s, timeout %s, pid %d", st.tid, state_name(st.state),
                  (st.timeout & _NTO_TIMEOUT_ACTIVE) ? "armed" : "not armed",
                  st.state == STATE_REPLY || st.state == STATE_SEND ? static_cast<int>(st.blocked.connect.pid) : 0);
    return got;
}

// Returns "" if every state decoded as expected, else the first mismatch.
std::string run()
{
    char path[64];
    std::snprintf(path, sizeof path, "/proc/%d/ctl", static_cast<int>(self_pid));
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return std::string("open own ctl: ") + std::strerror(errno);
    chid = ChannelCreate(_NTO_CHF_FIXED_PRIORITY);
    if (chid == -1) {
        close(fd);
        return std::string("ChannelCreate: ") + std::strerror(errno);
    }
    pthread_t tp, tc, tt;
    std::string problem;
    bool have_p = pthread_create(&tp, nullptr, park, nullptr) == 0;
    bool have_c = pthread_create(&tc, nullptr, wait_cv, nullptr) == 0;
    bool have_t = pthread_create(&tt, nullptr, wait_cv, &chid) == 0;
    if (!have_p || !have_c || !have_t) problem = "pthread_create failed";
    char b;
    struct _msg_info info;
    int rcvid = have_p ? MsgReceive(chid, &b, sizeof b, &info) : -1;
    if (problem.empty() && rcvid <= 0) problem = "MsgReceive did not get the park";
    for (int i = 0; problem.empty(); i++) {
        pthread_mutex_lock(&mu);
        int n = waiting;
        pthread_mutex_unlock(&mu);
        if (n == 2) break;
        if (i == 2000) problem = "the condvar threads never waited";
        struct timespec ms = {0, 1000000};
        nanosleep(&ms, nullptr);
    }
    if (problem.empty()) {
        problem = expect(fd, tp, opt.selftest_fault ? STATE_SEND : STATE_REPLY, false, self_pid);
        if (!problem.empty()) problem = "park: " + problem;
    }
    if (problem.empty()) {
        problem = expect(fd, tc, STATE_CONDVAR, false, 0);
        if (!problem.empty()) problem = "condvar: " + problem;
    }
    if (problem.empty()) {
        problem = expect(fd, tt, STATE_CONDVAR, true, 0);
        if (!problem.empty()) problem = "timed condvar: " + problem;
    }
    if (rcvid > 0) MsgReply(rcvid, 0, nullptr, 0);
    pthread_mutex_lock(&mu);
    go = true;
    pthread_cond_broadcast(&cv);
    pthread_mutex_unlock(&mu);
    if (have_p) pthread_join(tp, nullptr);
    if (have_c) pthread_join(tc, nullptr);
    if (have_t) pthread_join(tt, nullptr);
    ChannelDestroy(chid);
    close(fd);
    return problem;
}
} // namespace selftest

// --- members --------------------------------------------------------------

void drop_member(pid_t pid)
{
    auto it = members.find(pid);
    if (it == members.end()) return;
    for (auto p = parks.begin(); p != parks.end();) {
        if (p->second.pid == pid) {
            parked.erase({p->second.pid, p->second.tid});
            p = parks.erase(p);
        } else {
            ++p;
        }
    }
    for (auto t = timers.begin(); t != timers.end();) t = t->first.first == pid ? timers.erase(t) : std::next(t);
    if (it->second.ctl_fd >= 0) close(it->second.ctl_fd);
    hello_ocbs.erase(it->second.hello_ocb);
    members.erase(it);
}

Member *member_of(pid_t pid)
{
    auto it = members.find(pid);
    return it == members.end() ? nullptr : &it->second;
}

// --- event lines ----------------------------------------------------------

void take_line(Member &m, std::int32_t tid, std::string line)
{
    if (!line.empty() && line.back() == '\r') line.pop_back();
    if (line.size() > 4000) line.resize(4000);
    std::string kind, detail;
    std::size_t sp = line.find(' ');
    std::string head = line.substr(0, sp);
    if (evlog::valid_kind(head) && !evlog::reserved_kind(head)) {
        std::string rest = sp == std::string::npos ? std::string("{}") : line.substr(sp + 1);
        if (evlog::canon_flat_object(rest, detail)) kind = head;
    }
    if (kind.empty()) {
        kind = "out";
        if (evlog::valid_utf8(line)) {
            detail = "{\"text\":";
            evlog::escape_into(detail, line);
            detail += "}";
        } else {
            // Not UTF-8: keep the exact bytes as hex under a key of its own, so
            // no text line can be mistaken for them.
            static const char hex[] = "0123456789abcdef";
            detail = "{\"hex\":\"";
            for (unsigned char c : line) {
                detail.push_back(hex[c >> 4]);
                detail.push_back(hex[c & 0xf]);
            }
            detail += "\"}";
        }
    }
    elog.member_event(elapsed(), m.slot, static_cast<std::uint32_t>(tid - 1), kind, detail);
    if (kind == "fail" || kind == "horizon")
        ln_slog("member slot %" PRIu32 " logged %s %s at virtual day %s", m.slot, kind.c_str(), detail.c_str(),
                vday(elapsed()).c_str());
}

// --- resource manager handlers --------------------------------------------

int on_read(resmgr_context_t *ctp, io_read_t *msg, RESMGR_OCB_T *ocb)
{
    int status = iofunc_read_verify(ctp, msg, ocb, nullptr);
    if (status != EOK) return status;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) return ENOSYS;
    std::uint64_t e = elapsed();
    std::uint64_t real = opt.real_base_ns + e;
    std::time_t secs = static_cast<std::time_t>(real / kSecond);
    struct tm tmv;
    gmtime_r(&secs, &tmv);
    char date[40];
    std::strftime(date, sizeof date, "%Y-%m-%dT%H:%M:%S", &tmv);
    char text[256];
    int n = std::snprintf(text, sizeof text,
                          "virtual day %" PRIu64 ".%06" PRIu64 "  elapsed_ns %" PRIu64 "  realtime %s.%09" PRIu64
                          "Z  members %zu  parked %zu\n",
                          e / kDay, (e % kDay) / (kDay / 1'000'000), e, date, real % kSecond, members.size(),
                          parks.size());
    std::size_t off = static_cast<std::size_t>(ocb->offset);
    std::size_t len = static_cast<std::size_t>(n);
    std::size_t give = off >= len ? 0 : std::min<std::size_t>(len - off, _IO_READ_GET_NBYTES(msg));
    ocb->offset += give;
    MsgReply(ctp->rcvid, static_cast<long>(give), text + std::min(off, len), give);
    return _RESMGR_NOREPLY;
}

int on_write(resmgr_context_t *ctp, io_write_t *msg, RESMGR_OCB_T *ocb)
{
    int status = iofunc_write_verify(ctp, msg, ocb, nullptr);
    if (status != EOK) return status;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) return ENOSYS;
    Member *m = member_of(ctp->info.pid);
    if (!m) return EPERM; // only members of the aged group may log
    request_thread(*m, ctp->info.tid);
    std::size_t n = static_cast<std::size_t>(_IO_WRITE_GET_NBYTES(msg));
    std::string data(n, '\0');
    if (n && resmgr_msgread(ctp, data.data(), n, sizeof msg->i) != static_cast<ssize_t>(n)) return EIO;
    std::string &buf = partial_lines[ocb];
    buf += data;
    std::size_t nl;
    while ((nl = buf.find('\n')) != std::string::npos) {
        take_line(*m, ctp->info.tid, buf.substr(0, nl));
        buf.erase(0, nl + 1);
    }
    _IO_SET_WRITE_NBYTES(ctp, n);
    return EOK;
}

int devctl_reply(resmgr_context_t *ctp, io_devctl_t *msg, const union warp_msg &out)
{
    std::memset(&msg->o, 0, sizeof msg->o);
    msg->o.ret_val = 0;
    msg->o.nbytes = sizeof out;
    std::memcpy(_DEVCTL_DATA(msg->o), &out, sizeof out);
    return _RESMGR_PTR(ctp, &msg->o, sizeof msg->o + sizeof out);
}

// True while the process pinned at startup is alive. The procfs handle stays
// bound to that process across its exec (its start time changes on exec, so
// warpd does not compare start times) and fails once it has exited; from then
// on admission is closed.
bool admitted_alive()
{
    if (admission_closed) return false;
    procfs_info info;
    std::memset(&info, 0, sizeof info);
    if (devctl(admit_fd, DCMD_PROC_INFO, &info, sizeof info, nullptr) != EOK || info.pid != opt.admit_pid) {
        admission_closed = true;
        return false;
    }
    return true;
}

int on_hello(resmgr_context_t *ctp, io_devctl_t *msg, RESMGR_OCB_T *ocb, union warp_msg in)
{
    pid_t pid = ctp->info.pid;
    if (in.hello.version != WARP_PROTO_VERSION) return EPROTO;
    if (opt.admit_pid > 0 && (pid != opt.admit_pid || !admitted_alive())) {
        ln_slog("refused a hello from pid %d: only pid %d may join this run", static_cast<int>(pid),
                static_cast<int>(opt.admit_pid));
        return EPERM;
    }
    drop_member(pid); // a re-hello after fork or exec replaces the old entry
    char path[64];
    std::snprintf(path, sizeof path, "/proc/%d/ctl", static_cast<int>(pid));
    int ctl = open(path, O_RDONLY | O_CLOEXEC);
    if (ctl < 0) return errno;
    shm_handle_t h;
    if (shm_create_handle(page_fd, pid, O_RDONLY, &h, 0) == -1) {
        int e = errno;
        close(ctl);
        return e;
    }
    std::uint32_t slot = next_slot;
    if (in.hello.slot_hint >= 0) {
        if (in.hello.slot_hint > 1023) {
            close(ctl);
            return EINVAL;
        }
        slot = static_cast<std::uint32_t>(in.hello.slot_hint);
        for (auto &[p, m] : members)
            if (m.slot == slot) {
                close(ctl);
                return EEXIST;
            }
    }
    next_slot = std::max(next_slot, slot + 1);
    Member m;
    m.pid = pid;
    m.slot = slot;
    m.ctl_fd = ctl;
    m.hello_ocb = ocb;
    members[pid] = m;
    hello_ocbs[ocb] = pid;
    had_members = true;
    ln_slog("member slot %" PRIu32 " joined: pid %d", slot, static_cast<int>(pid));
    union warp_msg out;
    std::memset(&out, 0, sizeof out);
    out.hello.version = WARP_PROTO_VERSION;
    out.hello.member = slot;
    out.hello.slot_hint = in.hello.slot_hint;
    out.hello.page = h;
    return devctl_reply(ctp, msg, out);
}

int on_park(resmgr_context_t *ctp, io_devctl_t *msg, union warp_msg in)
{
    Member *m = member_of(ctp->info.pid);
    if (!m) return EPERM;
    request_thread(*m, ctp->info.tid);
    std::uint64_t deadline = in.park.deadline_ns;
    if (deadline <= elapsed()) {
        union warp_msg out;
        std::memset(&out, 0, sizeof out);
        out.park.deadline_ns = deadline;
        out.park.now_ns = elapsed();
        return devctl_reply(ctp, msg, out);
    }
    std::uint64_t token = next_token++;
    parks[token] = Park{ctp->rcvid, ctp->info.pid, ctp->info.tid, deadline};
    parked.insert({ctp->info.pid, ctp->info.tid});
    heap.push(Due{deadline, m->slot, kPark, static_cast<std::uint32_t>(ctp->info.tid - 1), 0, token});
    return _RESMGR_NOREPLY;
}

int on_timer(resmgr_context_t *ctp, io_devctl_t *msg, int dcmd, union warp_msg in)
{
    Member *m = member_of(ctp->info.pid);
    if (!m) return EPERM;
    request_thread(*m, ctp->info.tid);
    union warp_msg out;
    std::memset(&out, 0, sizeof out);
    if (dcmd == DCMD_WARP_TIMER_NEW) {
        // libwarp picks the id (so a default SIGALRM can carry it as its value).
        std::int32_t id = in.timer.id;
        if (id < WARP_TIMER_ID_BASE || timers.count({m->pid, id})) return EEXIST;
        VTimer t;
        t.pid = m->pid;
        t.member = m->slot;
        t.rcvid = ctp->rcvid;
        t.event = in.timer.event;
        timers[{m->pid, id}] = t;
        out.timer.id = id;
        return devctl_reply(ctp, msg, out);
    }
    auto it = timers.find({m->pid, in.timer.id});
    if (it == timers.end()) return EINVAL;
    VTimer &t = it->second;
    std::uint64_t now = elapsed();
    std::uint64_t left = t.expiry > now ? t.expiry - now : 0;
    out.timer.id = in.timer.id;
    if (dcmd == DCMD_WARP_TIMER_GET) {
        out.timer.value_ns = t.expiry ? left : 0;
        out.timer.interval_ns = t.interval;
        out.timer.overrun = t.overrun;
        return devctl_reply(ctp, msg, out);
    }
    if (dcmd == DCMD_WARP_TIMER_DEL) {
        timers.erase(it); // its heap entry goes stale
        return devctl_reply(ctp, msg, out);
    }
    // SET
    out.timer.old_value_ns = t.expiry ? left : 0;
    out.timer.old_interval_ns = t.interval;
    t.interval = in.timer.interval_ns;
    t.rcvid = ctp->rcvid;
    if (in.timer.value_ns == 0) {
        t.expiry = 0;
        t.token = 0;
    } else {
        t.expiry = std::max(in.timer.value_ns, now);
        push_timer(it->first, t);
    }
    return devctl_reply(ctp, msg, out);
}

// warpctl swap-fixed (the bench's F key): which ventd build the aged copy's
// next start runs. The request comes from outside the aged group and never
// reaches the running member: warpd records the choice in its --next-build
// file and the bench's start script reads that file when it launches the next
// run, whose one process warpd admits with --admit-only. A member of the
// group may not choose its own build, and only root may ask. The request is
// not an event in the run's log, so the run's event hash stays the hash of
// the program's own events.
int on_swap(resmgr_context_t *ctp, io_devctl_t *msg, union warp_msg in)
{
    if (member_of(ctp->info.pid)) return EPERM;
    struct _client_info *ci = nullptr;
    if (iofunc_client_info_ext(ctp, 0, &ci, 0) != EOK || ci == nullptr) return EPERM;
    bool root = ci->cred.euid == 0;
    iofunc_client_info_ext_free(&ci);
    if (!root) return EPERM;
    if (opt.next_build_path == nullptr) return ENOTSUP;
    in.swap.build[sizeof in.swap.build - 1] = '\0';
    std::string build = in.swap.build;
    if (build != "fixed" && build != "faulty") return EINVAL;
    // The bench folder may be writable by other users, so the temporary file
    // is created afresh and never through a link: unlink whatever has its name
    // (a link is removed, not followed), then create it exclusively.
    std::string tmp = std::string(opt.next_build_path) + ".tmp";
    std::string line = build + "\n";
    if (unlink(tmp.c_str()) != 0 && errno != ENOENT) return errno;
    int fd = open(tmp.c_str(), O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0644);
    if (fd < 0) return errno;
    bool written = write(fd, line.data(), line.size()) == static_cast<ssize_t>(line.size());
    if (close(fd) != 0 || !written) {
        unlink(tmp.c_str());
        return EIO;
    }
    if (std::rename(tmp.c_str(), opt.next_build_path) != 0) return errno;
    std::uint64_t e = elapsed();
    std::fprintf(stderr, "warpd: swap: the aged copy's next start runs the %s build (requested at virtual day %s)\n",
                 build.c_str(), vday(e).c_str());
    ln_slog("swap: the aged copy's next start runs the %s build (requested at virtual day %s)", build.c_str(),
            vday(e).c_str());
    union warp_msg out;
    std::memset(&out, 0, sizeof out);
    std::memcpy(out.swap.build, build.c_str(), build.size());
    out.swap.now_ns = e;
    return devctl_reply(ctp, msg, out);
}

int on_devctl(resmgr_context_t *ctp, io_devctl_t *msg, RESMGR_OCB_T *ocb)
{
    int status = iofunc_devctl_default(ctp, msg, ocb);
    if (status != _RESMGR_DEFAULT) return status;
    int dcmd = msg->i.dcmd;
    if (dcmd != DCMD_WARP_HELLO && dcmd != DCMD_WARP_PARK && dcmd != DCMD_WARP_TIMER_NEW &&
        dcmd != DCMD_WARP_TIMER_SET && dcmd != DCMD_WARP_TIMER_GET && dcmd != DCMD_WARP_TIMER_DEL &&
        dcmd != DCMD_WARP_SWAP)
        return ENOTTY;
    if (msg->i.nbytes < sizeof(union warp_msg)) return EINVAL;
    union warp_msg in;
    std::memcpy(&in, _DEVCTL_DATA(msg->i), sizeof in); // the receive buffer is reused after we return
    switch (dcmd) {
    case DCMD_WARP_HELLO: return on_hello(ctp, msg, ocb, in);
    case DCMD_WARP_PARK: return on_park(ctp, msg, in);
    case DCMD_WARP_SWAP: return on_swap(ctp, msg, in);
    default: return on_timer(ctp, msg, dcmd, in);
    }
}

int on_unblock(resmgr_context_t *ctp, io_pulse_t *msg, RESMGR_OCB_T *ocb)
{
    for (auto it = parks.begin(); it != parks.end(); ++it) {
        if (it->second.rcvid != ctp->rcvid) continue;
        // take_unblocks() may already have answered this request, and the
        // thread may since have parked again under the same rcvid.
        if (!unblock_requested(ctp->rcvid)) return _RESMGR_NOREPLY;
        parked.erase({it->second.pid, it->second.tid});
        parks.erase(it); // its heap entry goes stale
        MsgError(ctp->rcvid, EINTR);
        return _RESMGR_NOREPLY;
    }
    return iofunc_unblock_default(ctp, msg, ocb);
}

int on_close_ocb(resmgr_context_t *ctp, void *reserved, RESMGR_OCB_T *ocb)
{
    auto pl = partial_lines.find(ocb);
    if (pl != partial_lines.end()) {
        Member *m = member_of(ctp->info.pid);
        if (m && !pl->second.empty()) take_line(*m, ctp->info.tid, pl->second);
        partial_lines.erase(pl);
    }
    auto h = hello_ocbs.find(ocb);
    if (h != hello_ocbs.end()) {
        ln_slog("member pid %d left at virtual day %s", static_cast<int>(h->second), vday(elapsed()).c_str());
        drop_member(h->second);
    }
    return iofunc_close_ocb_default(ctp, reserved, ocb);
}

int on_poll(message_context_t *, int, unsigned, void *)
{
    poll_armed = false;
    idle_poll_fired = true;
    return 0; // try_release runs after every handled message
}

void on_signal(int) { stop_requested = 1; }

// --- setup ----------------------------------------------------------------

[[noreturn]] void usage()
{
    std::fprintf(stderr,
                 "usage: warpd [--path P] [--log FILE --header FILE] [--exit-when-empty] [--prio N]\n"
                 "             [--runmask HEX] [--epoch UNIX_SECONDS] [--poll-us N] [--no-quiescence-check]\n"
                 "             [--allow-threads] [--admit-only PID] [--next-build FILE] [--selftest-fault]\n");
    std::exit(2);
}

pid_t parse_pid(const char *s)
{
    char *end = nullptr;
    errno = 0;
    long v = std::strtol(s, &end, 10);
    if (!std::isdigit(static_cast<unsigned char>(s[0])) || errno != 0 || *end != '\0' || v <= 0 || v > INT_MAX) {
        std::fprintf(stderr, "warpd: --admit-only needs a process id, got '%s'\n", s);
        usage();
    }
    return static_cast<pid_t>(v);
}

void parse(int argc, char **argv)
{
    for (int i = 1; i < argc; i++) {
        std::string a = argv[i];
        auto next = [&]() -> const char * {
            if (i + 1 >= argc) usage();
            return argv[++i];
        };
        if (a == "--path") opt.path = next();
        else if (a == "--log") opt.log_path = next();
        else if (a == "--header") opt.header_path = next();
        else if (a == "--next-build") opt.next_build_path = next();
        else if (a == "--exit-when-empty") opt.exit_when_empty = true;
        else if (a == "--no-quiescence-check") opt.quiesce_check = false;
        else if (a == "--allow-threads") opt.allow_threads = true;
        else if (a == "--selftest-fault") opt.selftest_fault = true;
        else if (a == "--admit-only") opt.admit_pid = parse_pid(next());
        else if (a == "--prio") opt.priority = std::atoi(next());
        else if (a == "--runmask") opt.runmask = static_cast<unsigned>(std::strtoul(next(), nullptr, 16));
        else if (a == "--epoch") opt.real_base_ns = std::strtoull(next(), nullptr, 10) * kSecond;
        else if (a == "--poll-us") opt.poll_us = static_cast<unsigned>(std::strtoul(next(), nullptr, 10));
        else usage();
    }
    if ((opt.log_path == nullptr) != (opt.header_path == nullptr)) usage();
}

std::string read_header(const char *path)
{
    std::ifstream in(path);
    std::string line;
    if (!in || !std::getline(in, line) || line.size() < 2 || line.front() != '{' || line.back() != '}') {
        std::fprintf(stderr, "warpd: header file %s must hold one JSON object line\n", path);
        std::exit(1);
    }
    return line;
}

void die(const char *what)
{
    std::fprintf(stderr, "warpd: %s: %s\n", what, std::strerror(errno));
    std::exit(1);
}

} // namespace

int main(int argc, char **argv)
{
    parse(argc, argv);
    self_pid = getpid();
    ln_slog_open("warpd"); // our own events in slog2; a failure here logs nothing and changes nothing else

    if (opt.admit_pid > 0) {
        // Pin the admitted process before anything else; a pid that names no
        // live process ends warpd before it creates a log or /dev/warp.
        char path[64];
        std::snprintf(path, sizeof path, "/proc/%d/ctl", static_cast<int>(opt.admit_pid));
        admit_fd = open(path, O_RDONLY | O_CLOEXEC);
        if (admit_fd < 0 || !admitted_alive()) {
            std::fprintf(stderr, "warpd: --admit-only %d: no such process\n", static_cast<int>(opt.admit_pid));
            return 1;
        }
    }

    if (opt.log_path) {
        std::string header = read_header(opt.header_path);
        if (!elog.open(opt.log_path, header)) die("cannot create the event log (it must not exist yet)");
    }

    page_fd = shm_open(SHM_ANON, O_RDWR | O_CREAT, 0600);
    if (page_fd < 0 || ftruncate(page_fd, 4096) != 0) die("shm_open");
    page = static_cast<warp_page *>(mmap(nullptr, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, page_fd, 0));
    if (page == MAP_FAILED) die("mmap");
    page->magic = WARP_PAGE_MAGIC;
    page->version = WARP_PROTO_VERSION;
    page->mono_base_ns = opt.mono_base_ns;
    page->real_base_ns = opt.real_base_ns;
    page->seq = 0;
    page->elapsed_ns = 0;
    page->alive = 1;

    if (opt.runmask && ThreadCtl(_NTO_TCTL_RUNMASK, reinterpret_cast<void *>(static_cast<std::uintptr_t>(opt.runmask))) == -1)
        die("ThreadCtl(_NTO_TCTL_RUNMASK)");
    struct sched_param sp;
    std::memset(&sp, 0, sizeof sp);
    sp.sched_priority = opt.priority;
    if (int e = pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp); e != 0) {
        errno = e;
        die("pthread_setschedparam");
    }

    if (std::string problem = selftest::run(); !problem.empty()) {
        std::fprintf(stderr, "warpd: reader self-test failed: %s\n", problem.c_str());
        std::string detail = "{\"reason\":";
        evlog::escape_into(detail, "reader self-test failed: " + problem);
        detail += "}";
        if (opt.log_path) elog.void_run(0, detail);
        ln_slog("reader self-test failed: %s; the run is VOID", problem.c_str());
    } else {
        std::fprintf(stderr, "warpd: reader self-test passed (park on warpd, condvar, condvar with a timeout)\n");
        ln_slog("reader self-test passed (park on warpd, condvar, condvar with a timeout)");
    }

    // Fixed priority: the handler keeps warpd's own priority whatever the
    // sender's (probe P6). Unblock and disconnect: warpd hears about clients
    // that are signalled or die while parked.
    int chid = ChannelCreate(_NTO_CHF_FIXED_PRIORITY | _NTO_CHF_UNBLOCK | _NTO_CHF_DISCONNECT);
    if (chid == -1) die("ChannelCreate");
    dispatch_t *dpp = dispatch_create_channel(chid, 0);
    if (!dpp) die("dispatch_create_channel");

    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &connect_funcs, _RESMGR_IO_NFUNCS, &io_funcs);
    io_funcs.read = on_read;
    io_funcs.write = on_write;
    io_funcs.devctl = on_devctl;
    io_funcs.unblock = on_unblock;
    io_funcs.close_ocb = on_close_ocb;
    iofunc_attr_init(&warp_attr, S_IFNAM | 0666, nullptr, nullptr);

    resmgr_attr_t ra;
    std::memset(&ra, 0, sizeof ra);
    ra.nparts_max = 1;
    ra.msg_max_size = 4096;
    if (resmgr_attach(dpp, &ra, opt.path, _FTYPE_ANY, 0, &connect_funcs, &io_funcs, &warp_attr) == -1)
        die("resmgr_attach");

    int code = pulse_attach(dpp, MSG_FLAG_ALLOC_PULSE, 0, on_poll, nullptr);
    int self_coid = message_connect(dpp, MSG_FLAG_SIDE_CHANNEL);
    if (code == -1 || self_coid == -1) die("pulse_attach");
    struct sigevent ev;
    SIGEV_PULSE_INIT(&ev, self_coid, opt.priority, code, 0);
    if (timer_create(CLOCK_MONOTONIC, &ev, &poll_timer) == -1) die("timer_create");

    struct sigaction sa;
    std::memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_signal;
    sigaction(SIGTERM, &sa, nullptr);
    sigaction(SIGINT, &sa, nullptr);

    std::fprintf(stderr, "warpd: ready path=%s pid=%d prio=%d runmask=0x%x log=%s\n", opt.path,
                 static_cast<int>(self_pid), opt.priority, opt.runmask, opt.log_path ? opt.log_path : "-");
    if (opt.admit_pid > 0)
        ln_slog("ready: %s attached by pid %d at priority %d; only pid %d may join", opt.path,
                static_cast<int>(self_pid), opt.priority, static_cast<int>(opt.admit_pid));
    else
        ln_slog("ready: %s attached by pid %d at priority %d", opt.path, static_cast<int>(self_pid), opt.priority);

    dispatch_context_t *ctp = dispatch_context_alloc(dpp);
    for (;;) {
        dispatch_context_t *got = dispatch_block(ctp);
        if (stop_requested) break;
        if (!got) {
            if (errno == EINTR) continue;
            die("dispatch_block");
        }
        ctp = got;
        dispatch_handler(ctp);
        if (stop_requested) break;
        try_release();
        if (opt.exit_when_empty && had_members && members.empty()) finish_and_exit(0);
    }
    // Stopped by a signal while the run was live: the run is VOID.
    if (had_members && !members.empty())
        elog.void_run(elapsed(), std::string("{\"reason\":\"warpd stopped\"}"));
    finish_and_exit(0);
}
