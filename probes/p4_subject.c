/* P4 probe subject: a process whose threads sit in known kernel states.
 *
 * Threads: reply (MsgSend to a child server that never replies), nanosleep
 * (600 s), semtimed (sem_timedwait 600 s), sem (sem_wait, no timeout), cond
 * (pthread_cond_wait, no timeout), condtimed (pthread_cond_timedwait 600 s),
 * spin (busy loop), runmask (busy loop pinned to CPU 3 with
 * ThreadCtl(_NTO_TCTL_RUNMASK), used by P7). One POSIX timer is armed for 600 s.
 *
 * Usage: p4_subject <seconds to live>
 */
#include <errno.h>
#include <pthread.h>
#include <semaphore.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static pid_t server_pid;
static int server_chid;
static sem_t sem_a, sem_b;
static pthread_mutex_t mtx = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv_a = PTHREAD_COND_INITIALIZER, cv_b = PTHREAD_COND_INITIALIZER;
static volatile int stop;

static void announce(const char *role)
{
    pthread_setname_np(pthread_self(), role);
    printf("THREAD tid=%d role=%s\n", (int)pthread_self(), role);
    fflush(stdout);
}

static void *t_reply(void *a)
{
    (void)a;
    announce("reply");
    int coid = ConnectAttach(0, server_pid, server_chid, _NTO_SIDE_CHANNEL, 0);
    printf("reply: coid=%d to pid=%d chid=%d\n", coid, (int)server_pid, server_chid);
    fflush(stdout);
    char m[8] = "hold", r[8];
    MsgSend(coid, m, sizeof m, r, sizeof r);
    return NULL;
}

static void *t_nanosleep(void *a)
{
    (void)a;
    announce("nanosleep");
    struct timespec d = { 600, 0 };
    nanosleep(&d, NULL);
    return NULL;
}

static void *t_semtimed(void *a)
{
    (void)a;
    announce("semtimed");
    struct timespec t;
    clock_gettime(CLOCK_REALTIME, &t);
    t.tv_sec += 600;
    sem_timedwait(&sem_a, &t);
    return NULL;
}

static void *t_sem(void *a)
{
    (void)a;
    announce("sem");
    sem_wait(&sem_b);
    return NULL;
}

static void *t_cond(void *a)
{
    (void)a;
    announce("cond");
    pthread_mutex_lock(&mtx);
    while (!stop) pthread_cond_wait(&cv_a, &mtx);
    pthread_mutex_unlock(&mtx);
    return NULL;
}

static void *t_condtimed(void *a)
{
    (void)a;
    announce("condtimed");
    struct timespec t;
    clock_gettime(CLOCK_REALTIME, &t);
    t.tv_sec += 600;
    pthread_mutex_lock(&mtx);
    pthread_cond_timedwait(&cv_b, &mtx, &t);
    pthread_mutex_unlock(&mtx);
    return NULL;
}

static void *t_spin(void *a)
{
    (void)a;
    announce("spin");
    volatile unsigned long x = 0;
    while (!stop) x++;
    return NULL;
}

static void *t_runmask(void *a)
{
    (void)a;
    announce("runmask");
    int r = ThreadCtl(_NTO_TCTL_RUNMASK, (void *)(uintptr_t)(1u << 3));
    printf("runmask: ThreadCtl(_NTO_TCTL_RUNMASK, 0x8) rc=%d errno=%d\n", r, r == -1 ? errno : 0);
    fflush(stdout);
    volatile unsigned long x = 0;
    while (!stop) x++;
    return NULL;
}

int main(int argc, char **argv)
{
    int live = argc > 1 ? atoi(argv[1]) : 60;
    int pfd[2];
    if (pipe(pfd) != 0) return 2;
    server_pid = fork();
    if (server_pid == 0) {
        /* Child: a server that receives one message and never replies. */
        int chid = ChannelCreate(0);
        if (write(pfd[1], &chid, sizeof chid) != sizeof chid) _exit(3);
        char buf[8];
        int rcvid = MsgReceive(chid, buf, sizeof buf, NULL);
        (void)rcvid;
        sleep((unsigned)live + 5);
        _exit(0);
    }
    if (read(pfd[0], &server_chid, sizeof server_chid) != sizeof server_chid) return 4;
    printf("SUBJECT pid=%d server_pid=%d server_chid=%d\n", (int)getpid(), (int)server_pid, server_chid);

    sem_init(&sem_a, 0, 0);
    sem_init(&sem_b, 0, 0);

    timer_t tid;
    struct sigevent ev;
    SIGEV_NONE_INIT(&ev);
    int r = timer_create(CLOCK_MONOTONIC, &ev, &tid);
    /* Designated fields: QNX lays out itimerspec as { it_value, it_interval }. */
    struct itimerspec its = { .it_value = { 600, 0 }, .it_interval = { 0, 0 } };
    int r2 = r == 0 ? timer_settime(tid, 0, &its, NULL) : -1;
    printf("TIMER id=%d create_rc=%d settime_rc=%d (600 s, MONOTONIC, SIGEV_NONE)\n", (int)tid, r, r2);
    /* A second timer with a real notification (SIGUSR1, blocked so it never fires here). */
    sigset_t ss;
    sigemptyset(&ss);
    sigaddset(&ss, SIGUSR1);
    pthread_sigmask(SIG_BLOCK, &ss, NULL);
    timer_t tid2;
    struct sigevent ev2;
    SIGEV_SIGNAL_INIT(&ev2, SIGUSR1);
    int r3 = timer_create(CLOCK_REALTIME, &ev2, &tid2);
    struct itimerspec its2 = { .it_value = { 700, 0 }, .it_interval = { 5, 0 } };
    int r4 = r3 == 0 ? timer_settime(tid2, 0, &its2, NULL) : -1;
    printf("TIMER id=%d create_rc=%d settime_rc=%d (700 s, interval 5 s, REALTIME, SIGEV_SIGNAL)\n", (int)tid2, r3, r4);
    struct itimerspec left;
    struct _timer_info ti;
    memset(&ti, 0, sizeof ti);
    int gi = timer_gettime(tid, &left);
    int ii = TimerInfo(getpid(), tid, 0, &ti);
    printf("SELF timer_gettime rc=%d left=%lld s; TimerInfo rc=%d flags=0x%x itime.nsec=%llu otime.nsec=%llu\n", gi,
           (long long)left.it_value.tv_sec, ii, ti.flags, (unsigned long long)ti.itime.nsec,
           (unsigned long long)ti.otime.nsec);
    fflush(stdout);

    void *(*fns[])(void *) = { t_reply, t_nanosleep, t_semtimed, t_sem, t_cond, t_condtimed, t_spin, t_runmask };
    pthread_t th[8];
    for (int i = 0; i < 8; i++) pthread_create(&th[i], NULL, fns[i], NULL);
    sleep((unsigned)live);
    stop = 1;
    kill(server_pid, SIGTERM);
    waitpid(server_pid, NULL, 0);
    printf("SUBJECT exiting\n");
    fflush(stdout);
    _exit(0);
}
