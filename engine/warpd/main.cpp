// warpd: the /dev/warp resource manager, the virtual clock authority for one
// group of member processes.
//
// - Members load libwarp.so with LD_PRELOAD. Each process says hello once and
//   gets a read-only mapping of the clock page (shm_create_handle, O_RDONLY).
//   With --admit-only PID (given once per admitted process), only those
//   processes may say hello; any other process, their own children included,
//   is refused, so it cannot join or log. warpd holds each admitted process's
//   procfs handle from startup: the handle follows the process through exec
//   and fails once it has exited, and then admission closes for that process
//   for good, so a later process given the same pid number never joins. With
//   admitted processes, warpd moves virtual time only once each of them has
//   joined or exited, so every run starts from the same group.
// - A timed wait becomes a devctl(DCMD_WARP_PARK) that warpd does not answer
//   at once: the sender stays REPLY-blocked and warpd keeps its rcvid in a
//   min-heap of virtual deadlines (earliest first, ties broken by logical
//   member slot, thread slot and timer id, never by the real clock).
// - warpd releases exactly one entry at a time, and only while the whole group
//   is quiescent: every thread of every member is either REPLY-blocked on a
//   park that warpd holds, or blocked with no kernel timeout armed. It asks the
//   kernel (devctl DCMD_PROC_TIDSTATUS on /proc/<pid>/ctl) instead of trusting
//   the members. A thread blocked with a real kernel timeout is an escape: the
//   group is not quiescent and warpd logs an `uncovered` event. Without
//   --hold the scan reads one thread at a time, which is sound for one
//   single-thread member only; a second live thread voids the run. With
//   --hold warpd stops every member process (DCMD_PROC_STOP) before it reads
//   any thread and resumes them after (DCMD_PROC_RUN), so the read is one
//   snapshot of the whole group, several processes and threads included.
// - A member process that is exiting (the kernel has marked it terminating)
//   is not quiet, but its waits are not escapes: QNX 8.0 closes an exiting
//   process's connections from that process's own thread, with a kernel
//   timeout. warpd waits for its close instead of voiding the run.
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
    bool hold = false;          // stop every member before a scan, so the scan is one snapshot
    bool closed_group = false;  // nothing outside the group acts on it: a quiet group with nothing due is a stall
    bool real_clock_ties = false; // planted test only: break equal deadlines by real arrival time
    std::vector<pid_t> admit_pids; // with --admit-only: the processes that may join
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
    bool leaving = false; // it said goodbye (DCMD_WARP_BYE): it is exiting; never hold it again
    bool rw = false;      // ctl_fd is open for write (--hold): warpd is attached to it as a debugger
};

enum DueKind : std::uint32_t { kTimer = 0, kPark = 1 };

struct Due {
    std::uint64_t deadline;
    std::uint32_t member;
    std::uint32_t kind;
    std::uint32_t tid;
    std::int32_t timer_id;
    std::uint64_t token;
    std::uint64_t arrival_real_ns; // real time it was pushed; used only by --real-clock-ties
};

bool real_clock_ties_flag = false; // opt.real_clock_ties, readable before opt is declared

struct DueLater {
    bool operator()(const Due &a, const Due &b) const
    {
        // Planted defect (--real-clock-ties, tests only): equal deadlines go to
        // whichever request reached warpd first in real time, so the order
        // depends on scheduling and the event hash changes from run to run.
        if (real_clock_ties_flag)
            return std::tie(a.deadline, a.arrival_real_ns, a.token) > std::tie(b.deadline, b.arrival_real_ns, b.token);
#ifdef WARP_PLANTED_LATEST_FIRST
        // Planted defect, a separate build only (engine/Makefile planted/warpd-latest-first,
        // tests/guest/planted_p5g.py misorder): the latest deadline is released first.
        if (a.deadline != b.deadline) return a.deadline < b.deadline;
#endif
        return std::tie(a.deadline, a.member, a.kind, a.tid, a.timer_id, a.token) >
               std::tie(b.deadline, b.member, b.kind, b.tid, b.timer_id, b.token);
    }
};

std::uint64_t real_now_ns()
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return static_cast<std::uint64_t>(ts.tv_sec) * kSecond + static_cast<std::uint64_t>(ts.tv_nsec);
}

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
    std::int32_t signo = 0;   // the signal event raises, 0 if it raises none
    bool to_thread = false;   // that signal goes to one thread (SIGEV_SIGNAL_THREAD)
    bool unanswered = false;  // it raised that signal, and no read since has found it taken
    std::uint64_t expiry = 0; // absolute elapsed; 0 = disarmed
    std::uint64_t interval = 0;
    std::uint32_t overrun = 0; // expirations while signo was still pending, since timer_getoverrun last read them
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
using SignalKey = std::tuple<pid_t, std::int32_t, bool>; // a member, a signal number, sent to a thread
std::set<SignalKey> foreign_signals; // seen pending, and not raised by a live virtual timer
std::set<std::tuple<std::uint32_t, std::uint32_t, unsigned>> uncovered_seen;
std::uint64_t next_token = 1;
std::uint32_t next_slot = 0;
bool had_members = false;

// One process named by --admit-only.
struct Admit {
    pid_t pid = 0;
    int fd = -1;         // procfs handle opened at startup, before the process could exit
    bool closed = false; // set once that process is gone; never cleared
    bool joined = false; // it has said hello at least once
    // The current run of wrong answers from the handle (see admit_state).
    bool failing = false;
    std::uint64_t failing_since_ns = 0; // real time of the run's first wrong answer
    std::uint64_t counted_ns = 0;       // real time of the run's last counted wrong answer
    unsigned wrong_answers = 0;         // counted at most once per half idle poll
    bool recovered = false;             // a run of wrong answers has ended with a right one (said once)
};
std::vector<Admit> admits;

enum class Admitted { alive, unsure, gone };

// An admitted process is gone only once its handle's answers have stayed wrong
// this long and over this many polls. Both bounds, so a guest stalled by its
// host across one exec cannot close admission either.
constexpr std::uint64_t kAdmitGoneAfterNs = 2 * kSecond;
constexpr unsigned kAdmitGoneAnswers = 5;

// What the admitted process's procfs handle says now. The handle stays bound
// to that process across its exec (its start time changes on exec, so warpd
// does not compare start times) and fails once it has exited. While the
// process execs, the same handle also fails for a moment: on QNX 8.0 it answers
// EINVAL, then names the process again (tests/guest/admit_exec.c), and an
// exited process answers EINVAL too. So one wrong answer is not proof the
// process is gone, and closing admission on it voided runs whose launcher was
// between exec calls ("no admitted process joined", docs/lanes/ln-bench-void.md).
// A wrong answer makes the process unsure; it is gone, and admission closes for
// good, only once the answers have stayed wrong for kAdmitGoneAfterNs and
// kAdmitGoneAnswers polls. A right answer ends the run of wrong ones; the first
// time that happens warpd says so once on stderr and in slog2 (no count, no time),
// which tests/guest/planted_p5g.py admitexec reads.
Admitted admit_state(Admit &a)
{
    if (a.closed) return Admitted::gone;
    procfs_info info;
    std::memset(&info, 0, sizeof info);
    if (devctl(a.fd, DCMD_PROC_INFO, &info, sizeof info, nullptr) == EOK && info.pid == a.pid) {
        if (a.failing && !a.recovered) {
            a.recovered = true;
            std::fprintf(stderr, "warpd: admitted pid %d answered wrong and then right again (an exec); still admitted\n",
                         static_cast<int>(a.pid));
            ln_slog("admitted pid %d answered wrong and then right again (an exec); still admitted",
                    static_cast<int>(a.pid));
        }
        a.failing = false;
        return Admitted::alive;
    }
    const std::uint64_t now = real_now_ns();
    if (!a.failing) {
        a.failing = true;
        a.failing_since_ns = a.counted_ns = now;
        a.wrong_answers = 1;
        return Admitted::unsure;
    }
    // Several callers can ask in one wake-up; count one answer per half poll.
    if (now - a.counted_ns >= std::uint64_t{opt.idle_poll_us} * 500) {
        a.counted_ns = now;
        a.wrong_answers++;
    }
    if (now - a.failing_since_ns >= kAdmitGoneAfterNs && a.wrong_answers >= kAdmitGoneAnswers) {
        a.closed = true;
        return Admitted::gone;
    }
    return Admitted::unsure;
}

Admit *admit_of(pid_t pid)
{
    for (auto &a : admits)
        if (a.pid == pid) return &a;
    return nullptr;
}

// True once every admitted process has joined or is gone. Until then virtual
// time does not move, so a group of several processes always starts together
// at virtual time 0, whichever process the kernel started first. With no
// --admit-only the group is whatever has joined. A process warpd is unsure of
// (its handle failed while it may be in an exec) has not joined and is not gone.
// Every process not yet joined is asked each time, so the waits of several that
// die together run at once, not one after another.
bool group_formed()
{
    bool formed = true;
    for (auto &a : admits)
        if (!a.joined && admit_state(a) != Admitted::gone) formed = false;
    return formed;
}

std::string busy_thread; // the first thread the last scan found not quiet, for ORDER VIOLATION
std::string scan_states; // every thread the last scan read, for the stall report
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

[[noreturn]] void finish_and_exit(int code)
{
    if (!finished) {
        finished = true;
        const char *outcome = "NONE";
        if (elog.is_open()) {
            bool written = elog.finish(&outcome);
            if (!(elog.close_file() && written)) {
                // Without its footer the log is no evidence, so warpd names no outcome and fails.
                outcome = "NOT_WRITTEN";
                code = 1;
                std::fprintf(stderr, "warpd: the event log %s could not be written to its end\n", opt.log_path);
                ln_slog("the event log could not be written to its end; the run has no result");
            }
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
    // Diagnostic for development (stderr only): the kernel call the thread is
    // in, its timeout flags, for SEND or REPLY the server it waits on, and the
    // member process's flags.
    procfs_info pi;
    std::memset(&pi, 0, sizeof pi);
    int pr = devctl(m.ctl_fd, DCMD_PROC_INFO, &pi, sizeof pi, nullptr);
    std::fprintf(stderr,
                 "warpd: uncovered member=%" PRIu32 " pid=%d tid=%d state=%s syscall=%d timeout=0x%x flags=0x%x "
                 "tid_flags=0x%x blocked_pid=%d blocked_chid=%d warpd_pid=%d process_flags=0x%x (rc %d)\n",
                 m.slot, static_cast<int>(m.pid), st.tid, state_name(s), st.syscall, st.timeout, st.flags,
                 st.tid_flags, s == STATE_SEND || s == STATE_REPLY ? static_cast<int>(st.blocked.connect.pid) : 0,
                 s == STATE_SEND || s == STATE_REPLY ? st.blocked.connect.chid : 0, static_cast<int>(self_pid),
                 static_cast<unsigned>(pi.flags), pr);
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

// only_parks: the group has more than one member and the scan is not one
// snapshot (no --hold), so only a park on warpd counts as quiet (see the
// comment above group_quiet).
bool thread_quiet(const Member &m, const procfs_status &st, bool only_parks)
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
    if (s == STATE_SEND || s == STATE_REPLY) {
        pid_t server = st.blocked.connect.pid;
        if (s == STATE_REPLY && server == self_pid) {
            const Park *p = park_of(m.pid, st.tid);
            return p != nullptr && !unblock_requested(p->rcvid); // a pending unblock is not quiet
        }
        // With --hold, a message to another member waits on that member, which
        // is held too: it is quiet like a semaphore wait (QNX message passing
        // inside the group). A message to warpd is a request warpd has not read
        // yet, and one to any other server can end on its own: not quiet.
        return opt.hold && server != self_pid && members.count(server) != 0;
    }
    return !only_parks;
}

// Without --hold the scan reads one thread at a time. In a group of one
// single-thread member nothing in the group can wake that thread once it is
// read as blocked, so a quiet scan holds until warpd itself acts. The counted
// ventd runs (evidence/counted-3/) are single-member and single-thread and
// were made this way, enforced by warp-run --one-thread (RLIMIT_NTHR=1), by
// warpd --admit-only, and by the runner and verifier refusing a log with a
// second member or thread.
//
// With --hold (hold_member below) every member is stopped before any thread
// is read, so the scan is one snapshot and none of the races below can
// happen: a blocked thread counts as quiet whatever it waits on and whoever
// would wake it, with any number of members and threads.
//
// Without --hold, with several members, a member read as blocked on a
// semaphore, condvar, mutex or message queue can be woken by another member
// through a shared object, and that member can then block before the scan
// reads it. Every thread was read as blocked while one runs
// (tests/guest/planted_fixes.py pingpong). Only a park on warpd cannot be
// undone by another member, since warpd alone replies to it, so with more than
// one member and no --hold the scan counts a thread as quiet only if it is
// parked on warpd (with no unblock pending) or has exited. The cost: a member
// that stays blocked on another member's object, or waits for a virtual
// timer's signal or pulse instead of parking, is never quiet, so warpd never
// releases and the run does not finish.
//
// Without --hold, with two threads in one member, one read as blocked can be
// woken by another that then blocks elsewhere, or exits, before it is read, so
// the scan cannot show quiescence: a member seen with any thread but its first,
// live or exited and not yet joined, makes the run VOID unless --hold or
// --allow-threads (development runs only, never counted). So does a request
// (park, timer or log line) from any thread but the first, which shows a
// second thread even if no scan has caught it. A thread created, run and
// joined entirely between two reads leaves neither trace; the counted ventd
// runs close that gap by starting the member with warp-run --one-thread,
// which sets the kernel's per-process thread limit (RLIMIT_NTHR) to 1 so
// pthread_create fails (docs/ASSUMPTIONS.md, Engine limits).
void second_thread(const Member &m, std::int32_t tid, const char *why)
{
    if (opt.allow_threads || opt.hold || elog.voided()) return;
    char detail[240];
    std::snprintf(detail, sizeof detail,
                  "{\"member\":%" PRIu32 ",\"reason\":\"%s; without --hold the quiescence check covers "
                  "single-thread members only\",\"tid\":%d}",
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

// A member process the kernel is tearing down (terminating, or a zombie), or
// one that is already gone (procfs then refuses the read). QNX 8.0 closes an
// exiting process's connections from that process's own thread: the thread
// reads SEND or REPLY in MsgSendv with a SEND and REPLY kernel timeout armed,
// on warpd for its /dev/warp descriptors and on every other server it had
// open (docs/lanes/ln-q1.md, "Why 2 of 5 development runs went VOID"). Those
// are not escaped waits. group_quiet reads the process flags before any
// thread of the member: one that is exiting is not quiet and its threads are
// not read. Without --hold a process can still start its teardown between the
// flags read and the thread read; with --hold it is stopped in between.
bool member_exiting(const Member &m)
{
    procfs_info pi;
    std::memset(&pi, 0, sizeof pi);
    if (devctl(m.ctl_fd, DCMD_PROC_INFO, &pi, sizeof pi, nullptr) != EOK) return true; // gone or being torn down
    return (pi.flags & (_NTO_PF_TERMING | _NTO_PF_ZOMBIE)) != 0;
}

// --hold: stop one member process before any thread is read.
// DCMD_PROC_STOP returns once every thread of the process has stopped. On the
// QNX 8.0 guest (probe P11, evidence/hold-probe/): a blocked thread keeps its
// state (REPLY, SEM, CONDVAR, NANOSLEEP) and its kernel timeout flag, and no
// unblock request reaches the server it waits on; a running thread reads
// STOPPED; a held thread that another process wakes (sem_post) stops reading
// as blocked and does not run until resumed; no blocked call returns early.
// So while every member is held, a thread can only go from quiet to not
// quiet, never back: a scan that reads every thread as quiet after the last
// member is held saw one moment, the moment the last member stopped, when the
// whole group was quiet together.
//
// The handle open for write makes warpd the member's debugger, and the
// kernel stops a debugged process when it terminates (thread STOPPED, debug
// reason _DEBUG_WHY_TERMINATED, procfs refuses DCMD_PROC_RUN with ENXIO) until
// that handle closes; with _DEBUG_FLAG_RLC set the close lets it go on. Two
// development runs left a member stopped in its exit this way
// (docs/lanes/ln-q1.md). So warpd lets go of a member before it exits: libwarp
// says goodbye at exit (DCMD_WARP_BYE), and warpd then closes the write
// handle and keeps a read-only one (release_debugger). A member that dies
// without saying goodbye (a signal, _exit) is let go at the next scan that
// finds it exiting. warpd never stops a member that said goodbye or that the
// kernel marks as exiting.
bool hold_member(const Member &m)
{
    procfs_status st;
    std::memset(&st, 0, sizeof st);
    return devctl(m.ctl_fd, DCMD_PROC_STOP, &st, sizeof st, nullptr) == EOK;
}

// Closes warpd's write (debugger) handle on a member and keeps a read-only
// one for the reads that follow. With _DEBUG_FLAG_RLC the close lets a member
// run again if it is stopped, its stop at termination included.
void release_debugger(Member &m)
{
    if (!m.rw) return;
    char path[64];
    std::snprintf(path, sizeof path, "/proc/%d/ctl", static_cast<int>(m.pid));
    int ro = open(path, O_RDONLY | O_CLOEXEC); // fails once the process is gone; reads then fail too
    close(m.ctl_fd);
    m.ctl_fd = ro;
    m.rw = false;
}

// Returns false if the member could not be resumed and is not exiting.
bool resume_member(Member &m)
{
    procfs_run run;
    std::memset(&run, 0, sizeof run);
    int r = devctl(m.ctl_fd, DCMD_PROC_RUN, &run, sizeof run, nullptr);
    if (r == EOK) return true;
    if (member_exiting(m)) { // it started to exit while held: let it go on
        release_debugger(m);
        return true;
    }
    std::fprintf(stderr, "warpd: could not resume member %" PRIu32 " (pid %d): %s\n", m.slot,
                 static_cast<int>(m.pid), std::strerror(r));
    if (!elog.voided())
        elog.void_run(elapsed(), "{\"reason\":\"warpd stopped a member that then could not be resumed\"}");
    return false;
}

void note_thread(std::string &out, const Member &m, int tid, const char *what)
{
    char buf[96];
    std::snprintf(buf, sizeof buf, "%smember %" PRIu32 " thread %d %s", out.empty() ? "" : "; ", m.slot, tid - 1,
                  what);
    out += buf;
}

void drop_member(pid_t pid);

// Every thread of every member is read on every scan, even after one is found
// not quiet, so the thread count does not depend on which thread was busy.
// Members are taken in slot order, so any report of the scan is the same from
// run to run. With --hold every member is stopped first and resumed after (see
// hold_member), so the result describes one moment of the whole group.
bool group_quiet()
{
    bool quiet = true;
    // The names are kept only when a report needs them (ORDER VIOLATION, stall).
    const bool keep = opt.closed_group || !opt.quiesce_check;
    busy_thread.clear();
    scan_states.clear();
    std::vector<Member *> order;
    for (auto &[pid, m] : members) order.push_back(&m);
    std::sort(order.begin(), order.end(), [](const Member *a, const Member *b) { return a->slot < b->slot; });
    auto busy = [&](const Member &m, int tid, const char *what) {
        quiet = false;
        if (keep && busy_thread.empty()) note_thread(busy_thread, m, tid, what);
    };
    std::vector<Member *> scan, held;
    for (Member *m : order) {
        if (m->leaving) { // it said goodbye: not quiet, never held, wait for its close
            busy(*m, 1, "is leaving");
            continue;
        }
        if (opt.hold) {
            if (member_exiting(*m)) {
                release_debugger(*m); // a stop at termination waits for warpd's handle to close
                busy(*m, 1, "is exiting");
                continue;
            }
            if (!hold_member(*m)) {
                busy(*m, 1, "could not be held");
                continue;
            }
            held.push_back(m);
        }
        scan.push_back(m);
    }
    const bool only_parks = members.size() > 1 && !opt.hold;
    for (Member *mp : scan) {
        Member &m = *mp;
        if (member_exiting(m)) { // with --hold: it started to exit before the hold took
            busy(m, 1, "is exiting");
            continue;
        }
        procfs_status st;
        std::memset(&st, 0, sizeof st);
        st.tid = 1;
        for (;;) {
            int r = tid_status(m.ctl_fd, st);
            if (r == ESRCH) break;
            if (r != EOK) { // process going away: wait for its close
                busy(m, st.tid, "could not be read");
                break;
            }
            if (st.tid != 1)
                second_thread(m, st.tid, st.state == STATE_DEAD ? "member has an exited thread other than its first"
                                                                : "member has more than one live thread");
            bool q = thread_quiet(m, st, only_parks);
            if (keep) note_thread(scan_states, m, st.tid, state_name(st.state));
            if (!q) busy(m, st.tid, state_name(st.state));
            st.tid++;
        }
    }
    std::vector<pid_t> lost;
    for (Member *m : held)
        if (!resume_member(*m)) lost.push_back(m->pid);
    for (pid_t pid : lost) {
        // It can never take part again and the run is already VOID. Its parked
        // threads get an error (libwarp then prints WARP LOST and exits), so
        // none waits for a reply that will never come.
        for (auto &[token, park] : parks)
            if (park.pid == pid) MsgError(park.rcvid, EIO);
        drop_member(pid);
        quiet = false;
    }
    return quiet;
}

// One real one-shot timer drives both polls; a shorter request replaces a
// longer pending one. Without it warpd could sleep through a release that is
// due, so a timer that will not arm ends the run.
void arm_poll(unsigned us)
{
    if (poll_armed && armed_us <= us) return;
    armed_us = us;
    struct itimerspec its;
    std::memset(&its, 0, sizeof its);
    its.it_value.tv_sec = us / 1'000'000;
    its.it_value.tv_nsec = static_cast<long>(us % 1'000'000) * 1000;
    if (timer_settime(poll_timer, 0, &its, nullptr) != 0) {
        std::fprintf(stderr, "warpd: cannot arm the poll timer: %s\n", std::strerror(errno));
        elog.void_run(elapsed(), "{\"reason\":\"warpd could not arm its poll timer\"}");
        finish_and_exit(1);
    }
    poll_armed = true;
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

// The last instant at which both virtual clocks still fit 64 bits of
// nanoseconds. Virtual time never goes past it: a deadline after it never comes.
std::uint64_t last_instant() { return UINT64_MAX - std::max(opt.mono_base_ns, opt.real_base_ns); }

// Queues the timer's expiry. One that never comes leaves the timer armed with
// nothing due.
void push_timer(std::pair<pid_t, std::int32_t> key, VTimer &t)
{
    if (t.expiry > last_instant()) {
        t.token = 0; // any heap entry it had goes stale
        return;
    }
    t.token = next_token++;
    heap.push(Due{t.expiry, t.member, kTimer, 0, key.second, t.token, real_now_ns()});
}

// --no-quiescence-check (planted test only): warpd releases without waiting
// for a quiet group, but still reads the group at each release. A release made
// while a member thread was running moves virtual time under that thread, so
// its later waits and log lines come out of deadline order: warpd prints
// ORDER VIOLATION and the run is VOID.
void order_violation(const Due &d)
{
    std::fprintf(stderr,
                 "warpd: ORDER VIOLATION: released the %s due at vns %" PRIu64 " (member %" PRIu32
                 ") while %s was not quiet\n",
                 d.kind == kPark ? "park" : "timer", d.deadline, d.member, busy_thread.c_str());
    if (elog.voided()) return;
    std::string detail = "{\"busy\":";
    evlog::escape_into(detail, busy_thread);
    char rest[200];
    std::snprintf(rest, sizeof rest,
                  ",\"reason\":\"ORDER VIOLATION: virtual time advanced while a member thread was running\","
                  "\"released_member\":%" PRIu32 ",\"released_vns\":%" PRIu64 "}",
                  d.member, d.deadline);
    detail += rest;
    elog.void_run(elapsed(), detail);
}

bool stale(const Due &d)
{
    if (d.kind == kPark) return parks.count(d.token) == 0;
    for (auto &[key, t] : timers)
        if (t.member == d.member && key.second == d.timer_id && t.token == d.token && t.expiry == d.deadline)
            return false;
    return true;
}

enum class Pending { no, yes, unreadable };

// Whether the timer's signal waits to be taken by its member: on the process,
// or for a SIGEV_SIGNAL_THREAD event on one of its threads. *queues: the
// program handles it with SA_SIGINFO, so the kernel queues every copy sent.
Pending signal_pending(const Member &m, const VTimer &t, bool *queues)
{
    procfs_info pi;
    std::memset(&pi, 0, sizeof pi);
    if (devctl(m.ctl_fd, DCMD_PROC_INFO, &pi, sizeof pi, nullptr) != EOK) return Pending::unreadable;
    *queues = sigismember(&pi.sig_queue, t.signo) == 1;
    if (!t.to_thread) return sigismember(&pi.sig_pending, t.signo) == 1 ? Pending::yes : Pending::no;
    procfs_status st;
    std::memset(&st, 0, sizeof st);
    for (st.tid = 1;; st.tid++) {
        int r = tid_status(m.ctl_fd, st);
        if (r == ESRCH) return Pending::no; // past the last thread
        if (r != EOK) return Pending::unreadable;
        if (sigismember(&st.sig_pending, t.signo) == 1) return Pending::yes;
    }
}

void void_signal(const VTimer &t, const char *why)
{
    std::fprintf(stderr, "warpd: signal %d of a virtual timer: %s\n", static_cast<int>(t.signo), why);
    if (elog.voided()) return;
    char head[80];
    std::snprintf(head, sizeof head, "{\"member\":%" PRIu32 ",\"reason\":", t.member);
    std::string detail = head;
    evlog::escape_into(detail, std::string("a virtual timer's signal: ") + why);
    std::snprintf(head, sizeof head, ",\"signal\":%d}", static_cast<int>(t.signo));
    detail += head;
    elog.void_run(elapsed(), detail);
}

// A timer that raises a signal has expired. Returns true if warpd should send
// the signal, false if this expiration is an overrun.
//
// The kernel's own timers each keep one pending signal, however the program
// handles it, and count what expires meanwhile. Copies sent with MsgDeliverEvent do
// not behave like that (tests/guest/timer_compare.c): with SA_SIGINFO the kernel
// queues every copy, and without it all pending copies of one number, whoever
// sent them, become one. So warpd sends nothing while the timer's last signal
// is pending. procfs does not say who raised a pending signal, so when another
// source of the same number may be pending too, and warpd cannot give what the
// kernel would, the run is VOID. Limit: one raised by kill or sigqueue after
// the timer's own was taken looks like the timer's own.
bool signal_due(const std::pair<pid_t, std::int32_t> &key, VTimer &t)
{
    const SignalKey sig{t.pid, t.signo, t.to_thread};
    auto m = members.find(t.pid);
    bool queues = false;
    Pending pending = m == members.end() ? Pending::unreadable : signal_pending(m->second, t, &queues);
    if (pending == Pending::unreadable) {
        void_signal(t, "could not read whether the last one is still pending");
        return true;
    }
    bool others = foreign_signals.count(sig) != 0;
    for (auto &[k, u] : timers) {
        if (k == key || SignalKey{u.pid, u.signo, u.to_thread} != sig) continue;
        if (pending == Pending::no) u.unanswered = false;
        others = others || u.unanswered;
    }
    if (pending == Pending::no) {
        foreign_signals.erase(sig);
        t.unanswered = true;
        return true;
    }
    if (t.unanswered && !others) {
        if (t.overrun < DELAYTIMER_MAX) t.overrun++;
        return false;
    }
    if (t.unanswered || !queues) void_signal(t, "another source of the same signal may be pending with it");
    if (!others) foreign_signals.insert(sig);
    t.unanswered = true;
    return true;
}

// Releases at most one entry. Returns true if it released one.
bool release_one()
{
    take_unblocks(); // a timer released just before may have signalled a parked thread
    while (!heap.empty() && stale(heap.top())) heap.pop();
    if (heap.empty()) return false;
    if (!group_formed()) { // an admitted process has not joined yet: time stays at its start
        arm_poll(opt.idle_poll_us);
        return false;
    }
    if (opt.quiesce_check) {
        if (!group_quiet()) {
            arm_poll(opt.poll_us);
            return false;
        }
    } else if (!group_quiet()) {
        order_violation(heap.top());
    }
    // The scan can drop a member it could not resume, and its parks with it.
    while (!heap.empty() && stale(heap.top())) heap.pop();
    if (heap.empty()) return false;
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
        bool send = SIGEV_GET_TYPE(&t.event) != SIGEV_NONE && (t.signo == 0 || signal_due(key, t));
        if (send && MsgDeliverEvent(t.rcvid, &t.event) == -1) {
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
        if (t.interval != 0) {
            t.expiry = t.interval > UINT64_MAX - t.expiry ? UINT64_MAX : t.expiry + t.interval;
            push_timer(key, t);
        } else {
            t.expiry = 0;
            t.token = 0;
        }
        break;
    }
    return true;
}

// --closed-group: nothing outside the group acts on it (the run's launcher
// says so), so a group that is quiet with nothing due can never move again:
// every member thread waits for something only another member could give, and
// none of them can run. With --hold that reading is one snapshot of the group.
// warpd reports the stall with every thread's state, voids the run, ends the
// members (they would wait forever) and exits.
[[noreturn]] void stall()
{
    std::fprintf(stderr, "warpd: STALL: every member thread is blocked and nothing is due: %s\n",
                 scan_states.c_str());
    std::string detail = "{\"blocked\":";
    evlog::escape_into(detail, scan_states);
    detail += ",\"reason\":\"stall: every member thread is blocked and nothing is due\"}";
    elog.void_run(elapsed(), detail);
    for (auto &[pid, m] : members) kill(pid, SIGKILL);
    finish_and_exit(0);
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
    if (!group_formed()) {
        // Until every admitted process has joined or died, keep looking: one
        // can die without ever sending warpd a message. Under --hold, scan as
        // well, so a member that joined and then dies meanwhile is let go.
        if (fired && opt.hold && !members.empty()) group_quiet();
        arm_poll(opt.idle_poll_us);
        return;
    }
    if (!heap.empty() || members.empty()) return;
    if (opt.hold && (!opt.quiesce_check || !opt.closed_group)) {
        // Keep scanning while members exist, even when the group is quiet: a
        // member that dies without saying goodbye (a signal, _exit) is stopped
        // by the kernel at termination while warpd's write handle is open, and
        // only a scan lets it go (release_debugger).
        if (fired) group_quiet();
        arm_poll(opt.idle_poll_us);
        return;
    }
    if (!opt.quiesce_check) return;
    if (opt.closed_group) {
        // Nothing is due. In a closed group a quiet group can never move
        // again, so check now, and keep checking while members run.
        if (group_formed() && group_quiet()) stall();
        arm_poll(opt.idle_poll_us);
        return;
    }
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
// With no --log there is no run to void, and warpd exits 1 instead.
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
    // Bounded: a park thread that could not attach sends nothing.
    _Uint64t limit = 5 * kSecond;
    int rcvid = -1;
    if (have_p) {
        if (TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_RECEIVE, nullptr, &limit, nullptr) == -1)
            problem = std::string("TimerTimeout: ") + std::strerror(errno);
        else rcvid = MsgReceive(chid, &b, sizeof b, &info);
    }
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
    ChannelDestroy(chid); // before the joins: a send nobody received then fails instead of waiting
    pthread_mutex_lock(&mu);
    go = true;
    pthread_cond_broadcast(&cv);
    pthread_mutex_unlock(&mu);
    if (have_p) pthread_join(tp, nullptr);
    if (have_c) pthread_join(tc, nullptr);
    if (have_t) pthread_join(tt, nullptr);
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
    std::erase_if(foreign_signals, [pid](const SignalKey &s) { return std::get<0>(s) == pid; });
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

int on_hello(resmgr_context_t *ctp, io_devctl_t *msg, RESMGR_OCB_T *ocb, union warp_msg in)
{
    pid_t pid = ctp->info.pid;
    if (in.hello.version != WARP_PROTO_VERSION) return EPROTO;
    Admit *admit = admit_of(pid);
    // A hello comes from the new image's first code, after its exec, so the
    // admitted process's handle must answer right now (it did at every hello
    // in tests/guest/admit_exec.c --hello). An unsure handle is refused, not
    // closed: if the process lives, its handle answers again.
    if (!admits.empty() && (admit == nullptr || admit_state(*admit) != Admitted::alive)) {
        ln_slog("refused a hello from pid %d: it is not a live process this run admits", static_cast<int>(pid));
        return EPERM;
    }
    drop_member(pid); // a re-hello after fork or exec replaces the old entry
    char path[64];
    std::snprintf(path, sizeof path, "/proc/%d/ctl", static_cast<int>(pid));
    // --hold stops and resumes the member through this handle, which needs it
    // open for write. Run-on-last-close: if warpd dies while it holds the
    // member, the kernel lets the member run again (it then finds warpd gone).
    int ctl = open(path, (opt.hold ? O_RDWR : O_RDONLY) | O_CLOEXEC);
    if (ctl < 0) return errno;
    if (opt.hold) {
        std::uint32_t rlc = _DEBUG_FLAG_RLC;
        if (int e = devctl(ctl, DCMD_PROC_SET_FLAG, &rlc, sizeof rlc, nullptr); e != EOK) {
            close(ctl);
            return e;
        }
    }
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
    m.rw = opt.hold;
    m.hello_ocb = ocb;
    members[pid] = m;
    hello_ocbs[ocb] = pid;
    had_members = true;
    if (admit) admit->joined = true;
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
    if (deadline <= last_instant()) // else it stays parked until a signal or its exit
        heap.push(Due{deadline, m->slot, kPark, static_cast<std::uint32_t>(ctp->info.tid - 1), 0, token, real_now_ns()});
    return _RESMGR_NOREPLY;
}

// libwarp at exit: the member is leaving. It stays a member (its log lines
// still count) until its connections close, but it is not quiet and warpd
// never stops it again: a process must not be stopped while it exits
// (hold_member). Any thread may say it; it is not a request that needs the
// member's first thread.
int on_bye(resmgr_context_t *ctp, io_devctl_t *msg)
{
    Member *m = member_of(ctp->info.pid);
    if (!m) return EPERM;
    m->leaving = true;
    release_debugger(*m);
    union warp_msg out;
    std::memset(&out, 0, sizeof out);
    return devctl_reply(ctp, msg, out);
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
        t.signo = in.timer.signo;
        t.to_thread = (in.timer.flags & WARP_TIMER_TO_THREAD) != 0;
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
        if (in.timer.flags & WARP_TIMER_TAKE_OVERRUN) t.overrun = 0;
        return devctl_reply(ctp, msg, out);
    }
    if (dcmd == DCMD_WARP_TIMER_DEL) {
        bool queues = false; // unused here
        Pending last = t.unanswered ? signal_pending(*m, t, &queues) : Pending::no;
        if (last == Pending::unreadable) void_signal(t, "could not read whether the last one is still pending");
        if (last != Pending::no) foreign_signals.insert({t.pid, t.signo, t.to_thread}); // its signal outlives it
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
        dcmd != DCMD_WARP_BYE && dcmd != DCMD_WARP_SWAP)
        return ENOTTY;
    if (msg->i.nbytes < sizeof(union warp_msg)) return EINVAL;
    union warp_msg in;
    std::memcpy(&in, _DEVCTL_DATA(msg->i), sizeof in); // the receive buffer is reused after we return
    switch (dcmd) {
    case DCMD_WARP_HELLO: return on_hello(ctp, msg, ocb, in);
    case DCMD_WARP_PARK: return on_park(ctp, msg, in);
    case DCMD_WARP_BYE: return on_bye(ctp, msg);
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
                 "             [--allow-threads] [--admit-only PID ...] [--hold] [--closed-group]\n"
                 "             [--next-build FILE] [--selftest-fault] [--real-clock-ties]\n");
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

// Zero would disarm the poll timer, so warpd would never look at the group again.
unsigned parse_poll_us(const char *s)
{
    char *end = nullptr;
    errno = 0;
    unsigned long v = std::strtoul(s, &end, 10);
    if (!std::isdigit(static_cast<unsigned char>(s[0])) || errno != 0 || *end != '\0' || v == 0 || v > 1'000'000) {
        std::fprintf(stderr, "warpd: --poll-us needs a whole number from 1 to 1000000, got '%s'\n", s);
        usage();
    }
    return static_cast<unsigned>(v);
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
        else if (a == "--admit-only") opt.admit_pids.push_back(parse_pid(next()));
        else if (a == "--hold") opt.hold = true;
        else if (a == "--closed-group") opt.closed_group = true;
        else if (a == "--real-clock-ties") opt.real_clock_ties = true;
        else if (a == "--prio") opt.priority = std::atoi(next());
        else if (a == "--runmask") opt.runmask = static_cast<unsigned>(std::strtoul(next(), nullptr, 16));
        else if (a == "--epoch") opt.real_base_ns = std::strtoull(next(), nullptr, 10) * kSecond;
        else if (a == "--poll-us") opt.poll_us = parse_poll_us(next());
        else usage();
    }
    if ((opt.log_path == nullptr) != (opt.header_path == nullptr)) usage();
    if (opt.admit_pids.size() > 16) usage();
    for (std::size_t i = 0; i < opt.admit_pids.size(); i++)
        for (std::size_t j = 0; j < i; j++)
            if (opt.admit_pids[i] == opt.admit_pids[j]) {
                std::fprintf(stderr, "warpd: --admit-only %d is given twice\n", static_cast<int>(opt.admit_pids[i]));
                usage();
            }
    real_clock_ties_flag = opt.real_clock_ties;
    // Without --hold a group of several members is quiet only when every
    // thread is parked on warpd, so a deadlock between members would never be
    // seen as a stall.
    if (opt.closed_group && !opt.hold) {
        std::fprintf(stderr, "warpd: --closed-group needs --hold\n");
        usage();
    }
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

    for (pid_t pid : opt.admit_pids) {
        // Pin each admitted process before anything else; a pid that names no
        // live process ends warpd before it creates a log or /dev/warp.
        char path[64];
        std::snprintf(path, sizeof path, "/proc/%d/ctl", static_cast<int>(pid));
        Admit a;
        a.pid = pid;
        a.fd = open(path, O_RDONLY | O_CLOEXEC);
        // A process in an exec answers wrong for a moment: ask again until it
        // answers right or is gone.
        Admitted seen = a.fd < 0 ? Admitted::gone : admit_state(a);
        while (seen == Admitted::unsure) {
            struct timespec ms = {0, 1'000'000};
            nanosleep(&ms, nullptr);
            seen = admit_state(a);
        }
        if (seen != Admitted::alive) {
            std::fprintf(stderr, "warpd: --admit-only %d: no such process\n", static_cast<int>(pid));
            return 1;
        }
        admits.push_back(a);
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
        // With a log the VOID is on record. Without one nothing would carry it,
        // so warpd stops before any program can join.
        if (!opt.log_path) {
            ln_slog("reader self-test failed: %s; not starting", problem.c_str());
            return 1;
        }
        elog.void_run(0, detail);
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
    if (admits.size() == 1)
        ln_slog("ready: %s attached by pid %d at priority %d; only pid %d may join", opt.path,
                static_cast<int>(self_pid), opt.priority, static_cast<int>(admits.front().pid));
    else
        ln_slog("ready: %s attached by pid %d at priority %d; %zu admitted processes", opt.path,
                static_cast<int>(self_pid), opt.priority, admits.size());
    std::fprintf(stderr,
                 "warpd: mode hold=%d closed_group=%d quiescence_check=%d real_clock_ties=%d allow_threads=%d "
                 "admitted=%zu\n",
                 opt.hold ? 1 : 0, opt.closed_group ? 1 : 0, opt.quiesce_check ? 1 : 0, opt.real_clock_ties ? 1 : 0,
                 opt.allow_threads ? 1 : 0, admits.size());

    // With admitted processes, look at them even if none ever sends a message
    // (all of them may die before they join).
    if (!admits.empty()) arm_poll(opt.idle_poll_us);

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
        if (opt.exit_when_empty && members.empty() && (had_members || !admits.empty()) && group_formed()) {
            // With admitted processes, only once each has joined or died.
            if (!had_members && !elog.voided())
                elog.void_run(elapsed(), "{\"reason\":\"no admitted process joined\"}");
            finish_and_exit(0);
        }
    }
    // Stopped by a signal while the run was live: the run is VOID.
    if (had_members && !members.empty())
        elog.void_run(elapsed(), std::string("{\"reason\":\"warpd stopped\"}"));
    // Stopped before any admitted process joined (one may still have been in an
    // exec, or not yet known gone): no run took place, so the footer must not say
    // NO_FAILURE.
    else if (!had_members && !admits.empty() && !elog.voided())
        elog.void_run(elapsed(), std::string("{\"reason\":\"warpd stopped before an admitted process joined\"}"));
    finish_and_exit(0);
}
