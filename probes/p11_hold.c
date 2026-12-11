/* P11 probe: can warpd hold a whole member process still while it reads the
 * thread states, so the read is one consistent snapshot?
 *
 * Two roles in one binary, run by probes/run_p11.sh:
 *   p11_hold prober <shm> <cycles>   (root) creates the shared page and a
 *                                    channel, then waits for the subject
 *   p11_hold subject <shm>           (qnxuser, pinned to CPU 3 like a member)
 *
 * The subject starts five threads and leaves each in a known state:
 *   A  REPLY-blocked on the prober's channel (like a park on warpd)
 *   B  sem_wait on a shared semaphore the prober can post
 *   C  pthread_cond_wait with no timeout
 *   D  a busy loop that counts in the shared page
 *   E  nanosleep for 600 s (a real kernel timeout)
 * and the main thread waits on a second shared semaphore.
 *
 * The prober opens /proc/<pid>/ctl for write and, in each cycle, stops the
 * process (DCMD_PROC_STOP), reads every thread (DCMD_PROC_TIDSTATUS), and
 * resumes it (DCMD_PROC_RUN). It prints states, counts and yes/no answers,
 * never a duration:
 *   - does the busy counter stay still from the moment DCMD_PROC_STOP returns?
 *   - do blocked threads keep their blocked state while held?
 *   - does a held thread that is woken (B, by sem_post) stop reading as SEM?
 *   - does a stop raise an unblock request on A's message (the flag warpd
 *     reads before it counts a park as quiet)?
 *   - does stop and run make any blocked call return early (EINTR or a
 *     spurious wake), counted by the subject?
 * Then three facts warpd's --hold depends on:
 *   - can a second handle be opened for write while one is open?
 *   - with _DEBUG_FLAG_RLC set, does closing the handle that holds the
 *     process let it run again, also while a read-only handle stays open?
 *   - while the subject exits, does a stop still succeed, and can a run undo
 *     it once the process is terminating?
 *
 *   p11_hold release <pid>           (root) prints a process's debug state and
 *                                    tries DCMD_PROC_RUN on it (cleanup tool)
 *
 * Development probe, prototype, not for real-world use.
 */
#include <devctl.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <semaphore.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/debug.h>
#include <sys/mman.h>
#include <sys/neutrino.h>
#include <sys/procfs.h>
#include <sys/states.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

struct shared {
    volatile int subject_pid;
    volatile int server_pid;
    volatile int server_chid;
    volatile int ready;
    sem_t sb;    /* thread B waits here */
    sem_t sdone; /* the subject's main thread waits here */
    volatile unsigned long busy;
    volatile int stop_all;
    volatile int wake_b;
    volatile int eintr;
    volatile int spurious;
    volatile int replied;
};

static struct shared *sh;

static const char *state_name(unsigned s)
{
    static const char *n[] = {"DEAD", "RUNNING", "READY", "STOPPED", "SEND", "RECEIVE", "REPLY", "MQ_SEND",
                              "MQ_RECEIVE", "WAITPAGE", "SIGSUSPEND", "SIGWAITINFO", "NANOSLEEP", "MUTEX",
                              "CONDVAR", "JOIN", "INTR", "SEM", "WAITCTX", "RWLOCK_READ", "RWLOCK_WRITE",
                              "BARRIER", "PIPE"};
    return s < sizeof n / sizeof n[0] ? n[s] : "?";
}

static void ms(long n)
{
    struct timespec t = {n / 1000, (n % 1000) * 1000000L};
    nanosleep(&t, NULL);
}

/* --- subject ------------------------------------------------------------- */

static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv = PTHREAD_COND_INITIALIZER;
static int go;

static void *thr_a(void *arg)
{
    (void)arg;
    int coid = ConnectAttach(0, sh->server_pid, sh->server_chid, _NTO_SIDE_CHANNEL, 0);
    if (coid == -1) return NULL;
    __atomic_add_fetch(&sh->ready, 1, __ATOMIC_SEQ_CST);
    char b = 'a', r = 0;
    if (MsgSend(coid, &b, 1, &r, 1) == -1) {
        if (errno == EINTR) __atomic_add_fetch(&sh->eintr, 1, __ATOMIC_SEQ_CST);
    } else {
        sh->replied = 1;
    }
    return NULL;
}

static void *thr_b(void *arg)
{
    (void)arg;
    __atomic_add_fetch(&sh->ready, 1, __ATOMIC_SEQ_CST);
    while (!sh->stop_all) {
        if (sem_wait(&sh->sb) == -1) {
            if (errno == EINTR) __atomic_add_fetch(&sh->eintr, 1, __ATOMIC_SEQ_CST);
            continue;
        }
        if (!sh->stop_all) __atomic_add_fetch(&sh->wake_b, 1, __ATOMIC_SEQ_CST);
    }
    return NULL;
}

static void *thr_c(void *arg)
{
    (void)arg;
    pthread_mutex_lock(&mu);
    __atomic_add_fetch(&sh->ready, 1, __ATOMIC_SEQ_CST);
    while (!go) {
        int e = pthread_cond_wait(&cv, &mu);
        if (e == EINTR) __atomic_add_fetch(&sh->eintr, 1, __ATOMIC_SEQ_CST);
        if (!go) __atomic_add_fetch(&sh->spurious, 1, __ATOMIC_SEQ_CST);
    }
    pthread_mutex_unlock(&mu);
    return NULL;
}

static void *thr_d(void *arg)
{
    (void)arg;
    __atomic_add_fetch(&sh->ready, 1, __ATOMIC_SEQ_CST);
    while (!sh->stop_all) sh->busy++;
    return NULL;
}

static void *thr_e(void *arg)
{
    (void)arg;
    __atomic_add_fetch(&sh->ready, 1, __ATOMIC_SEQ_CST);
    struct timespec t = {600, 0};
    if (nanosleep(&t, NULL) == -1 && errno == EINTR) __atomic_add_fetch(&sh->eintr, 1, __ATOMIC_SEQ_CST);
    return NULL;
}

static int subject(void)
{
    struct {
        int size;
        unsigned run[1];
        unsigned inherit[1];
    } rm = {1, {0x8}, {0x8}};
    if (ThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET_INHERIT, &rm) == -1) {
        printf("SUBJECT runmask: %s\n", strerror(errno));
        return 1;
    }
    sh->subject_pid = getpid();
    pthread_t t[5];
    void *(*fn[5])(void *) = {thr_a, thr_b, thr_c, thr_d, thr_e};
    for (int i = 0; i < 5; i++)
        if (pthread_create(&t[i], NULL, fn[i], NULL) != 0) return 1;
    while (sem_wait(&sh->sdone) == -1) {
    }
    pthread_mutex_lock(&mu);
    go = 1;
    pthread_cond_broadcast(&cv);
    pthread_mutex_unlock(&mu);
    sh->stop_all = 1;
    sem_post(&sh->sb);
    for (int i = 0; i < 20 && !sh->replied; i++) ms(10);
    printf("SUBJECT eintr=%d spurious=%d wake_b=%d replied=%d\n", sh->eintr, sh->spurious, sh->wake_b,
           sh->replied);
    fflush(stdout);
    _exit(0); /* thread E is still in its 600 s sleep */
}

/* --- prober -------------------------------------------------------------- */

#define NT 6 /* main + A..E */
static const char *role[NT + 1] = {"?", "main", "A", "B", "C", "D", "E"};

static int read_tid(int fd, int tid, procfs_status *st)
{
    memset(st, 0, sizeof *st);
    st->tid = tid;
    int r = devctl(fd, DCMD_PROC_TIDSTATUS, st, sizeof *st, NULL);
    if (r == EOK && st->tid != tid) return ESRCH;
    return r;
}

static void show(int fd, const char *phase)
{
    for (int tid = 1; tid <= NT; tid++) {
        procfs_status st;
        int r = read_tid(fd, tid, &st);
        if (r != EOK) {
            printf("%s tid=%d (%s) read failed: %s\n", phase, tid, role[tid], strerror(r));
            continue;
        }
        printf("%s tid=%d (%s) state=%s timeout_active=%d debug_stopped=%d syscall=%d\n", phase, tid, role[tid],
               state_name(st.state), (st.timeout & _NTO_TIMEOUT_ACTIVE) ? 1 : 0,
               (st.flags & _DEBUG_FLAG_STOPPED) ? 1 : 0, st.syscall);
    }
}

static int unblock_req(int rcvid)
{
    struct _msg_info info;
    memset(&info, 0, sizeof info);
    if (MsgInfo(rcvid, &info) == -1) return -1;
    return (info.flags & _NTO_MI_UNBLOCK_REQ) ? 1 : 0;
}

static int do_stop(int fd)
{
    procfs_status st;
    memset(&st, 0, sizeof st);
    return devctl(fd, DCMD_PROC_STOP, &st, sizeof st, NULL);
}

static int do_run(int fd)
{
    procfs_run run;
    memset(&run, 0, sizeof run);
    return devctl(fd, DCMD_PROC_RUN, &run, sizeof run, NULL);
}

/* Spins for a while and reports whether the busy counter moved meanwhile. */
static int busy_moved(void)
{
    unsigned long b0 = sh->busy;
    for (volatile long i = 0; i < 3000000; i++) {
    }
    return sh->busy != b0;
}

static int prober(const char *name, int cycles)
{
    int chid = ChannelCreate(_NTO_CHF_UNBLOCK | _NTO_CHF_DISCONNECT);
    if (chid == -1) return 1;
    sh->server_pid = getpid();
    sh->server_chid = chid;
    printf("PROBER uid=%d ready shm=%s\n", (int)getuid(), name);
    fflush(stdout);
    for (int i = 0; i < 3000 && sh->ready < 5; i++) ms(10);
    if (sh->ready < 5) {
        printf("RESULT subject threads never started (ready=%d)\n", sh->ready);
        return 1;
    }
    char b;
    struct _msg_info info;
    int rcvid = MsgReceive(chid, &b, 1, &info);
    if (rcvid <= 0) {
        printf("RESULT MsgReceive failed: %s\n", strerror(errno));
        return 1;
    }
    ms(200); /* let B, C, E and main reach their waits */
    int pid = sh->subject_pid;
    char path[64];
    snprintf(path, sizeof path, "/proc/%d/ctl", pid);
    int fd = open(path, O_RDWR);
    printf("OPEN /proc/<subject>/ctl O_RDWR -> %s\n", fd >= 0 ? "ok" : strerror(errno));
    if (fd < 0) return 1;

    show(fd, "before");
    printf("before busy counter moving: %s\n", busy_moved() ? "yes" : "no");
    printf("before unblock request on A: %d\n", unblock_req(rcvid));

    int r = do_stop(fd);
    printf("DCMD_PROC_STOP rc=%d (%s)\n", r, r ? strerror(r) : "EOK");
    printf("held busy counter moving right after stop returned: %s\n", busy_moved() ? "yes" : "no");
    show(fd, "held");
    printf("held unblock request on A: %d\n", unblock_req(rcvid));
    sem_post(&sh->sb);
    procfs_status st;
    read_tid(fd, 3, &st);
    printf("held after sem_post: B state=%s\n", state_name(st.state));
    ms(50);
    printf("held B ran: %s\n", sh->wake_b ? "yes" : "no");

    r = do_run(fd);
    printf("DCMD_PROC_RUN rc=%d (%s)\n", r, r ? strerror(r) : "EOK");
    ms(100);
    show(fd, "after");
    printf("after busy counter moving: %s\n", busy_moved() ? "yes" : "no");
    printf("after B woke once: %s (wake_b=%d)\n", sh->wake_b == 1 ? "yes" : "no", sh->wake_b);
    printf("after unblock request on A: %d\n", unblock_req(rcvid));

    /* Repeated cycles: count violations. */
    int stop_fail = 0, run_fail = 0, moved = 0, unblock = 0, b_in_sem = 0, b_woken_quiet = 0;
    int a_not_reply = 0, c_not_condvar = 0, e_not_nanosleep = 0, main_not_sem = 0;
    for (int c = 0; c < cycles; c++) {
        if (do_stop(fd) != EOK) {
            stop_fail++;
            continue;
        }
        if (busy_moved()) moved++;
        if (unblock_req(rcvid) != 0) unblock++;
        if (read_tid(fd, 2, &st) != EOK || st.state != STATE_REPLY) a_not_reply++;
        if (read_tid(fd, 4, &st) != EOK || st.state != STATE_CONDVAR) c_not_condvar++;
        if (read_tid(fd, 6, &st) != EOK || st.state != STATE_NANOSLEEP) e_not_nanosleep++;
        if (read_tid(fd, 1, &st) != EOK || st.state != STATE_SEM) main_not_sem++;
        if (read_tid(fd, 3, &st) == EOK && st.state == STATE_SEM) {
            b_in_sem++;
            sem_post(&sh->sb);
            if (read_tid(fd, 3, &st) != EOK || st.state == STATE_SEM) b_woken_quiet++;
        }
        if (do_run(fd) != EOK) run_fail++;
        if (c % 64 == 0) ms(1);
    }
    ms(200);
    printf("CYCLES %d\n", cycles);
    printf("cycles stop failed: %d\n", stop_fail);
    printf("cycles run failed: %d\n", run_fail);
    printf("cycles busy counter moved after stop returned: %d\n", moved);
    printf("cycles unblock request on A while held: %d\n", unblock);
    printf("cycles A not REPLY: %d\n", a_not_reply);
    printf("cycles C not CONDVAR: %d\n", c_not_condvar);
    printf("cycles E not NANOSLEEP: %d\n", e_not_nanosleep);
    printf("cycles main not SEM: %d\n", main_not_sem);
    printf("cycles B read SEM while held: %d\n", b_in_sem);
    printf("cycles B still read SEM after sem_post while held: %d\n", b_woken_quiet);
    printf("B wakes counted by the subject: %d\n", sh->wake_b);
    printf("final unblock request on A: %d\n", unblock_req(rcvid));
    show(fd, "final");

    /* Only one handle may be open for write at a time. */
    int fd2 = open(path, O_RDWR);
    printf("second O_RDWR open while the first is open -> %s\n", fd2 >= 0 ? "ok" : strerror(errno));
    if (fd2 >= 0) close(fd2);

    /* Run-on-last-close: with _DEBUG_FLAG_RLC set, closing the last handle
     * while the process is stopped must let it run again (what keeps a member
     * from staying stopped if warpd dies while it holds it). */
    uint32_t rlc = _DEBUG_FLAG_RLC;
    r = devctl(fd, DCMD_PROC_SET_FLAG, &rlc, sizeof rlc, NULL);
    printf("DCMD_PROC_SET_FLAG RLC rc=%d (%s)\n", r, r ? strerror(r) : "EOK");
    r = do_stop(fd);
    printf("rlc stop rc=%d; busy counter moving while held: %s\n", r, busy_moved() ? "yes" : "no");
    close(fd);
    ms(50);
    printf("rlc after the holding handle closed, busy counter moving: %s\n", busy_moved() ? "yes" : "no");

    /* The same, with a read-only handle still open when the write handle
     * closes (warpd keeps one for its reads after it lets a member go). */
    fd = open(path, O_RDWR);
    r = fd < 0 ? errno : devctl(fd, DCMD_PROC_SET_FLAG, &rlc, sizeof rlc, NULL);
    int ro = open(path, O_RDONLY);
    int sr = do_stop(fd);
    printf("rlc+ro set rc=%d, read-only open %s, stop rc=%d; busy counter moving while held: %s\n", r,
           ro >= 0 ? "ok" : strerror(errno), sr, busy_moved() ? "yes" : "no");
    close(fd);
    ms(50);
    printf("rlc+ro after the write handle closed, read-only still open, busy counter moving: %s\n",
           busy_moved() ? "yes" : "no");
    if (ro >= 0) close(ro);

    /* A process that starts to exit while a handle is open for write (with
     * run-on-last-close set, as warpd sets it): stop and run it over and over
     * while it exits, then close the handle and see whether it is gone. */
    fd = open(path, O_RDWR);
    r = fd < 0 ? errno : devctl(fd, DCMD_PROC_SET_FLAG, &rlc, sizeof rlc, NULL);
    printf("exit: write handle with RLC rc=%d\n", r);
    char rep = 'r';
    MsgReply(rcvid, 0, &rep, 1);
    sem_post(&sh->sdone);
    int tries = 0, seen = 0;
    for (; tries < 200000 && fd >= 0; tries++) {
        int sr = do_stop(fd);
        procfs_info pi;
        memset(&pi, 0, sizeof pi);
        int ir = devctl(fd, DCMD_PROC_INFO, &pi, sizeof pi, NULL);
        int term = ir == EOK && (pi.flags & (_NTO_PF_TERMING | _NTO_PF_ZOMBIE));
        int rr = do_run(fd);
        if (term || ir != EOK) {
            seen = 1;
            printf("exit: stop rc=%d (%s), info rc=%d, terminating=%d, run rc=%d (%s), after %s\n", sr,
                   sr ? strerror(sr) : "EOK", ir, term ? 1 : 0, rr, rr ? strerror(rr) : "EOK",
                   tries ? "several stop and run cycles" : "the first cycle");
            break;
        }
    }
    if (!seen) printf("exit: never saw the subject terminating\n");
    ms(300);
    printf("exit: subject gone while the write handle is open: %s\n",
           kill(pid, 0) == -1 && errno == ESRCH ? "yes" : "no");
    if (fd >= 0) close(fd);
    ms(300);
    printf("exit: subject gone after the write handle closed: %s\n",
           kill(pid, 0) == -1 && errno == ESRCH ? "yes" : "no");
    return 0;
}

/* Resume a process left stopped by a debug stop (cleanup tool). */
static int release(int pid)
{
    char path[64];
    snprintf(path, sizeof path, "/proc/%d/ctl", pid);
    int ro = open(path, O_RDONLY);
    printf("open O_RDONLY: %s\n", ro >= 0 ? "ok" : strerror(errno));
    if (ro >= 0) {
        procfs_info pi;
        memset(&pi, 0, sizeof pi);
        int ir = devctl(ro, DCMD_PROC_INFO, &pi, sizeof pi, NULL);
        printf("info rc=%d flags=0x%x num_threads=%u\n", ir, (unsigned)pi.flags, (unsigned)pi.num_threads);
        procfs_status st;
        memset(&st, 0, sizeof st);
        st.tid = 1;
        int tr = devctl(ro, DCMD_PROC_TIDSTATUS, &st, sizeof st, NULL);
        printf("tid1 rc=%d state=%s flags=0x%x why=%u what=%u syscall=%d\n", tr, state_name(st.state),
               (unsigned)st.flags, st.why, st.what, st.syscall);
        close(ro);
    }
    int fd = open(path, O_RDWR);
    if (fd < 0) {
        printf("open O_RDWR: %s\n", strerror(errno));
        return 1;
    }
    procfs_status st;
    memset(&st, 0, sizeof st);
    int r0 = devctl(fd, DCMD_PROC_STATUS, &st, sizeof st, NULL);
    printf("status rc=%d flags=0x%x why=%u state=%s\n", r0, (unsigned)st.flags, st.why, state_name(st.state));
    int r = do_run(fd);
    printf("DCMD_PROC_RUN rc=%d (%s)\n", r, r ? strerror(r) : "EOK");
    close(fd);
    return r ? 1 : 0;
}

int main(int argc, char **argv)
{
    if (argc == 3 && strcmp(argv[1], "release") == 0) return release(atoi(argv[2]));
    if (argc < 3) {
        fprintf(stderr, "usage: p11_hold prober <shm> <cycles> | subject <shm>\n");
        return 2;
    }
    setvbuf(stdout, NULL, _IONBF, 0);
    int creating = strcmp(argv[1], "prober") == 0;
    int fd = shm_open(argv[2], O_RDWR | (creating ? O_CREAT | O_EXCL : 0), 0666);
    if (fd < 0) {
        printf("shm_open: %s\n", strerror(errno));
        return 1;
    }
    if (creating && (fchmod(fd, 0666) != 0 || ftruncate(fd, sizeof(struct shared)) != 0)) return 1;
    sh = mmap(NULL, sizeof *sh, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (sh == MAP_FAILED) return 1;
    if (creating) {
        if (sem_init(&sh->sb, 1, 0) || sem_init(&sh->sdone, 1, 0)) return 1;
        int rc = prober(argv[2], argc > 3 ? atoi(argv[3]) : 1000);
        shm_unlink(argv[2]);
        return rc;
    }
    for (int i = 0; i < 3000 && sh->server_chid == 0; i++) ms(10);
    return subject();
}
