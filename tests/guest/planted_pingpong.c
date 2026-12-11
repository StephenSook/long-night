/* PLANTED: two members wake each other while a third is parked.
 *
 * Three processes share three semaphores in one shared-memory object:
 *   parker  waits until a and b have started, then sleeps ten virtual
 *           seconds through libwarp and logs when it wakes.
 *   a       waits on s1 and posts s2, K times, then sleeps one virtual
 *           second through libwarp and logs when it wakes.
 *   b       posts s1 and waits on s2, K times, then exits.
 * The right order is a at one second, then the parker at ten. While a and b
 * pass the semaphores back and forth, a scan can read a as blocked on s1,
 * and b can then post s1 (waking a) and block on s2 before the scan reads b.
 * Every thread was read as blocked, a is running, and a warpd that trusts
 * that scan releases the parker first: the parker wakes at ten seconds and
 * a at eleven (review: cross-member wake race).
 *
 * Usage: planted_pingpong parker|a|b <tag> [rounds]. Run by
 * tests/guest/planted_fixes.py pingpong. Test fixture only.
 */
#include <fcntl.h>
#include <sched.h>
#include <semaphore.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

struct shared {
    int state; /* 0 new, 1 being set up, 2 ready */
    sem_t ready, s1, s2;
};

static struct shared *open_shared(const char *name)
{
    int fd = shm_open(name, O_RDWR | O_CREAT, 0600);
    if (fd < 0 || ftruncate(fd, sizeof(struct shared)) != 0) return NULL;
    struct shared *s = mmap(NULL, sizeof *s, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (s == MAP_FAILED) return NULL;
    int expect = 0;
    if (__atomic_compare_exchange_n(&s->state, &expect, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        if (sem_init(&s->ready, 1, 0) || sem_init(&s->s1, 1, 0) || sem_init(&s->s2, 1, 0)) return NULL;
        __atomic_store_n(&s->state, 2, __ATOMIC_RELEASE);
    }
    while (__atomic_load_n(&s->state, __ATOMIC_ACQUIRE) != 2) sched_yield();
    return s;
}

static int sleep_and_log(const char *role, time_t seconds)
{
    struct timespec t = {seconds, 0};
    if (nanosleep(&t, NULL) != 0) return 1;
    printf("read {\"role\":\"%s\",\"woke\":true}\n", role);
    return fflush(stdout) == 0 ? 0 : 1;
}

int main(int argc, char **argv)
{
    if (argc < 3) return 2;
    long rounds = argc > 3 ? atol(argv[3]) : 200000;
    char name[96];
    snprintf(name, sizeof name, "/lnpp-%s", argv[2]);
    struct shared *s = open_shared(name);
    if (s == NULL) return 3;
    if (strcmp(argv[1], "parker") == 0) {
        if (sem_wait(&s->ready) || sem_wait(&s->ready)) return 4;
        int rc = sleep_and_log("parker", 10);
        shm_unlink(name);
        return rc;
    }
    if (strcmp(argv[1], "a") == 0) {
        if (sem_post(&s->ready)) return 4;
        for (long i = 0; i < rounds; i++)
            if (sem_wait(&s->s1) || sem_post(&s->s2)) return 5;
        return sleep_and_log("a", 1);
    }
    if (strcmp(argv[1], "b") == 0) {
        if (sem_post(&s->ready)) return 4;
        for (long i = 0; i < rounds; i++)
            if (sem_post(&s->s1) || sem_wait(&s->s2)) return 5;
        return 0;
    }
    return 2;
}
