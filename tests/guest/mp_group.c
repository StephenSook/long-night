/* A group of two processes, or one process with two threads, that wait on
 * each other and on virtual time. Fixture for warpd --hold (the counted
 * multi-process runs of docs/PREREG.md, 2026-12-11 amendment, and the planted
 * tests in tests/guest/planted_fixes.py). Test fixture only.
 *
 * Usage: mp_group ties lead|follow <tag> <rounds>     two processes
 *        mp_group threads both <tag> <rounds>          one process, two threads
 *        mp_group refuse lead|follow <tag> <rounds>    two processes, one escapes
 *        mp_group stall a|b <tag>                      two processes that deadlock
 *        mp_group msg server|client <tag> <rounds>     two processes, QNX messages
 *
 * ties and threads: in each round k (S = one virtual second)
 *   lead    sleeps until base + k*S, logs `tick`, posts the shared semaphore,
 *           spins a random while, sleeps until base + k*S + S/2, logs `half`
 *   follow  waits on the semaphore (it is blocked on the other member, not on
 *           warpd), logs `tick`, spins a random while, sleeps until
 *           base + k*S + S/2, logs `half`
 * So every round both park on the same virtual instant, and which request
 * reaches warpd first changes from run to run: the spin length comes from
 * the process id. warpd must release them in its own deterministic order
 * (member slot, then thread), so the event log is the same in every run. The
 * expected log is written out in tools/verify_evidence.py (mp_expected).
 *
 * refuse: as ties, but in round 1 follow waits 3 real seconds in
 * sigtimedwait(), a kernel timeout libwarp does not wrap. warpd must log it as
 * an uncovered wait and the run must be VOID.
 *
 * stall: a sleeps one virtual second, logs, and waits on a semaphore only b
 * would post; b sleeps two virtual seconds, logs, and waits on one only a
 * would post. Nothing is due and nothing can run: warpd --closed-group must
 * report a stall at virtual second 2.
 *
 * msg: QNX message passing inside the group. In round k (t = (k-1) * 1.5 S)
 * the client logs `send` and MsgSends k to the server's channel; the server
 * logs `got`, sleeps until t + S/2 while the client waits for its reply,
 * logs `reply` and replies 10k; the client checks the value, logs `back` and
 * sleeps until t + 1.5 S. The client is REPLY-blocked on another member while
 * the server sleeps, which warpd --hold counts as quiet.
 *
 * Exit status: 0, or 2 for usage, 3 for shared memory, 4 for the partner never
 * starting, 5 for a failed wait or sleep.
 */
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <semaphore.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/neutrino.h>
#include <time.h>
#include <unistd.h>

#define S 1000000000LL

struct shared {
    int state; /* 0 new, 1 being set up, 2 ready */
    int mapped;
    sem_t go, sa, sb;
    int server_pid, server_chid; /* msg: published by the server */
};

static struct shared *sh;
static long long base;
static pthread_mutex_t out_mu = PTHREAD_MUTEX_INITIALIZER;

static int open_shared(const char *tag, int processes)
{
    char name[96];
    snprintf(name, sizeof name, "/lnmp-%s", tag);
    int fd = shm_open(name, O_RDWR | O_CREAT, 0600);
    if (fd < 0 || ftruncate(fd, sizeof(struct shared)) != 0) return 3;
    sh = mmap(NULL, sizeof *sh, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (sh == MAP_FAILED) return 3;
    int expect = 0;
    if (__atomic_compare_exchange_n(&sh->state, &expect, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        if (sem_init(&sh->go, 1, 0) || sem_init(&sh->sa, 1, 0) || sem_init(&sh->sb, 1, 0)) return 3;
        __atomic_store_n(&sh->state, 2, __ATOMIC_RELEASE);
    }
    for (long i = 0; __atomic_load_n(&sh->state, __ATOMIC_ACQUIRE) != 2; i++) {
        if (i > 200000000L) return 3; /* the other process never finished setting it up */
        sched_yield();
    }
    /* The last process to map the object removes its name; the mappings stay. */
    if (__atomic_add_fetch(&sh->mapped, 1, __ATOMIC_ACQ_REL) == processes) shm_unlink(name);
    for (long i = 0; __atomic_load_n(&sh->mapped, __ATOMIC_ACQUIRE) < processes; i++) {
        if (i > 200000000L) return 4;
        sched_yield();
    }
    return 0;
}

static long long now_ns(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (long long)t.tv_sec * S + t.tv_nsec;
}

static int sleep_until(long long ns)
{
    struct timespec t = {(time_t)(ns / S), (long)(ns % S)};
    return clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &t, NULL) == 0 ? 0 : 5;
}

static void emit(const char *kind, int k, const char *role)
{
    pthread_mutex_lock(&out_mu);
    printf("%s {\"k\":%d,\"role\":\"%s\"}\n", kind, k, role);
    fflush(stdout);
    pthread_mutex_unlock(&out_mu);
}

/* A spin of a length that changes from run to run (seeded by the process id),
 * with yields, so the two members reach their next sleep in either order. */
static void spin(uint64_t *rng)
{
    *rng = *rng * 6364136223846793005ULL + 1442695040888963407ULL;
    unsigned rounds = (unsigned)(*rng >> 33) % 24;
    for (unsigned r = 0; r < rounds; r++) {
        for (volatile int i = 0; i < 2000; i++) {
        }
        sched_yield();
    }
}

struct role {
    const char *name;
    int lead;
    int rounds;
    int refuse; /* follow only: one real timed wait in round 1 */
    uint64_t rng;
    int rc;
};

static void *run_role(void *arg)
{
    struct role *r = arg;
    for (int k = 1; k <= r->rounds && r->rc == 0; k++) {
        if (r->lead) {
            if ((r->rc = sleep_until(base + k * S)) != 0) break;
            emit("tick", k, r->name);
            sem_post(&sh->go);
        } else {
            while (sem_wait(&sh->go) != 0)
                if (errno != EINTR) {
                    r->rc = 5;
                    return NULL;
                }
            emit("tick", k, r->name);
        }
        if (r->refuse && k == 1) {
            sigset_t set;
            sigemptyset(&set);
            sigaddset(&set, SIGUSR2);
            pthread_sigmask(SIG_BLOCK, &set, NULL);
            struct timespec three = {3, 0};
            if (sigtimedwait(&set, NULL, &three) != -1 || errno != EAGAIN) {
                r->rc = 5;
                break;
            }
        } else {
            spin(&r->rng);
        }
        if ((r->rc = sleep_until(base + k * S + S / 2)) != 0) break;
        emit("half", k, r->name);
    }
    return NULL;
}

static int msg(const char *who, int rounds)
{
    if (strcmp(who, "server") == 0) {
        int chid = ChannelCreate(0);
        if (chid == -1) return 5;
        __atomic_store_n(&sh->server_chid, chid, __ATOMIC_RELEASE);
        __atomic_store_n(&sh->server_pid, (int)getpid(), __ATOMIC_RELEASE);
        for (int k = 1; k <= rounds; k++) {
            int value = 0;
            int rcvid = MsgReceive(chid, &value, sizeof value, NULL);
            if (rcvid <= 0 || value != k) return 5;
            emit("got", k, "server");
            if (sleep_until(base + (k - 1) * (3 * S / 2) + S / 2) != 0) return 5;
            emit("reply", k, "server");
            int answer = 10 * k;
            if (MsgReply(rcvid, 0, &answer, sizeof answer) == -1) return 5;
        }
        return 0;
    }
    if (strcmp(who, "client") != 0) return 2;
    for (long i = 0; __atomic_load_n(&sh->server_pid, __ATOMIC_ACQUIRE) == 0; i++) {
        if (i > 200000000L) return 4;
        sched_yield();
    }
    int coid = ConnectAttach(0, __atomic_load_n(&sh->server_pid, __ATOMIC_ACQUIRE),
                             __atomic_load_n(&sh->server_chid, __ATOMIC_ACQUIRE), _NTO_SIDE_CHANNEL, 0);
    if (coid == -1) return 5;
    for (int k = 1; k <= rounds; k++) {
        emit("send", k, "client");
        int answer = 0;
        if (MsgSend(coid, &k, sizeof k, &answer, sizeof answer) == -1 || answer != 10 * k) return 5;
        emit("back", k, "client");
        if (k < rounds && sleep_until(base + k * (3 * S / 2)) != 0) return 5;
    }
    return 0;
}

static int stall(const char *who)
{
    int a = strcmp(who, "a") == 0;
    if (sleep_until(base + (a ? 1 : 2) * S) != 0) return 5;
    emit("step", a ? 1 : 2, who);
    /* Each waits for a post only the other would make after its own wait. */
    if (sem_wait(a ? &sh->sa : &sh->sb) != 0) return 5;
    sem_post(a ? &sh->sb : &sh->sa);
    return 0;
}

int main(int argc, char **argv)
{
    if (argc < 4) return 2;
    const char *mode = argv[1], *who = argv[2], *tag = argv[3];
    int rounds = argc > 4 ? atoi(argv[4]) : 20;
    int threads = strcmp(mode, "threads") == 0;
    if (rounds < 1 || rounds > 1000) return 2;
    int rc = open_shared(tag, threads ? 1 : 2);
    if (rc) return rc;
    /* Virtual time does not move until the whole group has joined, so both
     * members read the same base: the virtual second they started in. */
    base = now_ns() / S * S;
    uint64_t seed = (uint64_t)getpid() * 2654435761ULL;
    if (strcmp(mode, "stall") == 0) return stall(who);
    if (strcmp(mode, "msg") == 0) return msg(who, rounds);
    if (threads) {
        struct role lead = {"lead", 1, rounds, 0, seed, 0}, follow = {"follow", 0, rounds, 0, seed ^ 0x9e3779b9ULL, 0};
        pthread_t t;
        if (pthread_create(&t, NULL, run_role, &follow) != 0) return 5;
        run_role(&lead);
        pthread_join(t, NULL);
        return lead.rc ? lead.rc : follow.rc;
    }
    if (strcmp(mode, "ties") != 0 && strcmp(mode, "refuse") != 0) return 2;
    int lead = strcmp(who, "lead") == 0;
    if (!lead && strcmp(who, "follow") != 0) return 2;
    struct role r = {lead ? "lead" : "follow", lead, rounds, !lead && strcmp(mode, "refuse") == 0, seed, 0};
    run_role(&r);
    return r.rc;
}
