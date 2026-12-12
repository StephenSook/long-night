/* admit_exec: does warpd's admission check hold while the admitted process execs?
 *
 * warpd --admit-only PID opens /proc/PID/ctl before the run starts and, until
 * that process has said hello, asks the handle for DCMD_PROC_INFO every 20 ms
 * (engine/warpd/main.cpp: admit_state, group_formed). The admitted process is
 * a launcher subshell that execs warp-run, which execs the member
 * (config/bench/start-aged.sh, engine/guest/run1.sh), so those polls run while
 * the process execs.
 *
 * Probe mode asks the same question as fast as it can while a child of its
 * own execs twice, as the launcher does, and sorts every answer:
 *   wrong     not "EOK, same pid", although a later answer was: the process
 *             was alive (it was between two program images), so each is an
 *             answer a poll could have read as the process being gone
 *   exited    answers after the child exited, before it was reaped
 *   reaped    the answer after it was reaped
 * Hello mode asks the question that warpd's on_hello asks: the child's new
 * program image, before main, sends the parent one byte, as libwarp's
 * constructor sends warpd its hello, and the parent asks the handle once.
 *
 * Chain mode is a launcher step: it execs itself N more times and then execs
 * the program, so the admitted process spends longer between program images
 * before it joins (tests/guest/planted_fixes.py admitexec).
 *
 * usage: admit_exec <rounds>
 *        admit_exec --hello <rounds>
 *        admit_exec --hop N                  (probe child: exec itself N more times, wait 50 ms, exit 0)
 *        admit_exec --chain N -- prog [args...]
 * Probe output: one line per round with a wrong answer, then
 *   admit-exec rounds=R execs=E transient_rounds=T longest_wrong_run=L wrong=<kinds> exited=<kinds> reaped=<kinds>
 * where L is the most wrong answers in a row and a kind is an errno name
 * (EINVAL, ESRCH, ENOENT, EBADF, else errnoN), or pid=N for EOK naming another
 * pid, with a count; none when there were none. Hello output:
 *   admit-exec-hello rounds=R hellos=H wrong=<kinds>
 * Exit status: 0 when no answer was wrong while the child lived, 1 when one
 * was, 2 on a setup error. Test fixture only, prototype, not for real-world use.
 */
#include <devctl.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/procfs.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define HOPS 2 /* the launcher's exec of warp-run, then warp-run's exec of the member */
#define MAX_KINDS 8

struct kind {
    int err;   /* errno from devctl, or 0 when devctl said EOK */
    pid_t pid; /* the pid the answer named when devctl said EOK */
    long count;
};

struct tally {
    struct kind k[MAX_KINDS];
    int n;
};

static struct tally wrong_t, exited_t, reaped_t;

static void count(struct tally *t, int err, pid_t pid, long n)
{
    for (int i = 0; i < t->n; i++)
        if (t->k[i].err == err && t->k[i].pid == pid) {
            t->k[i].count += n;
            return;
        }
    if (t->n < MAX_KINDS) t->k[t->n++] = (struct kind){err, pid, n};
}

static void print_tally(const char *name, const struct tally *t)
{
    printf(" %s=", name);
    if (t->n == 0) printf("none");
    for (int i = 0; i < t->n; i++) {
        const char *sep = i ? "," : "";
        switch (t->k[i].err) {
        case 0: printf("%spid=%d:%ld", sep, (int)t->k[i].pid, t->k[i].count); break;
        case EINVAL: printf("%sEINVAL:%ld", sep, t->k[i].count); break;
        case ESRCH: printf("%sESRCH:%ld", sep, t->k[i].count); break;
        case ENOENT: printf("%sENOENT:%ld", sep, t->k[i].count); break;
        case EBADF: printf("%sEBADF:%ld", sep, t->k[i].count); break;
        default: printf("%serrno%d:%ld", sep, t->k[i].err, t->k[i].count); break;
        }
    }
}

/* Hello mode, in the child: before main, as libwarp's constructor does, send
 * the parent one byte on the descriptor named by ADMIT_EXEC_HELLO and wait for
 * its answer on the other. */
__attribute__((constructor)) static void hello_before_main(void)
{
    const char *fds = getenv("ADMIT_EXEC_HELLO");
    int to = -1, from = -1;
    if (fds == NULL || sscanf(fds, "%d,%d", &to, &from) != 2) return;
    char c = 'h';
    if (write(to, &c, 1) != 1 || read(from, &c, 1) != 1) _exit(125);
}

static int hop(const char *self, int n)
{
    if (n > 0) {
        char arg[16];
        snprintf(arg, sizeof arg, "%d", n - 1);
        execl(self, self, "--hop", arg, (char *)NULL);
        _exit(127);
    }
    struct timespec ts = {0, 50 * 1000 * 1000};
    nanosleep(&ts, NULL);
    return 0;
}

static int chain(int argc, char **argv)
{
    /* argv: self --chain N -- prog [args...] */
    if (argc < 5 || strcmp(argv[3], "--") != 0) {
        fprintf(stderr, "usage: admit_exec --chain N -- prog [args...]\n");
        return 2;
    }
    int n = atoi(argv[2]);
    if (n > 0) {
        char arg[16];
        snprintf(arg, sizeof arg, "%d", n - 1);
        argv[2] = arg;
        execv(argv[0], argv);
    } else {
        execv(argv[4], &argv[4]);
    }
    fprintf(stderr, "admit_exec: exec: %s\n", strerror(errno));
    return 127;
}

static int hello_mode(const char *self, int rounds)
{
    long hellos = 0;
    for (int r = 0; r < rounds; r++) {
        int up[2], down[2], go[2];
        if (pipe(up) != 0 || pipe(down) != 0 || pipe(go) != 0) {
            perror("admit_exec: pipe");
            return 2;
        }
        pid_t child = fork();
        if (child < 0) {
            perror("admit_exec: fork");
            return 2;
        }
        if (child == 0) {
            char c, env[32];
            close(up[0]);
            close(down[1]);
            close(go[1]);
            if (read(go[0], &c, 1) != 1) _exit(126);
            close(go[0]);
            snprintf(env, sizeof env, "%d,%d", up[1], down[0]);
            setenv("ADMIT_EXEC_HELLO", env, 1);
            char arg[16];
            snprintf(arg, sizeof arg, "%d", HOPS - 1);
            execl(self, self, "--hop", arg, (char *)NULL);
            _exit(127);
        }
        close(up[1]);
        close(down[0]);
        close(go[0]);
        char path[64];
        snprintf(path, sizeof path, "/proc/%d/ctl", (int)child);
        int fd = open(path, O_RDONLY | O_CLOEXEC);
        if (fd < 0) {
            perror("admit_exec: open procfs handle");
            return 2;
        }
        if (write(go[1], "g", 1) != 1) {
            perror("admit_exec: write");
            return 2;
        }
        close(go[1]);
        char c;
        while (read(up[0], &c, 1) == 1) {
            procfs_info info;
            memset(&info, 0, sizeof info);
            int e = devctl(fd, DCMD_PROC_INFO, &info, sizeof info, NULL);
            hellos++;
            if (!(e == EOK && info.pid == child)) {
                count(&wrong_t, e, e == EOK ? info.pid : 0, 1);
                printf("admit-exec-hello round %d: a wrong answer at a hello\n", r);
            }
            if (write(down[1], "a", 1) != 1) {
                perror("admit_exec: write");
                return 2;
            }
        }
        close(up[0]);
        close(down[1]);
        close(fd);
        int status = 0;
        if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status) != 0) {
            fprintf(stderr, "admit_exec: hello round %d: the child did not exit 0 (status 0x%x)\n", r, status);
            return 2;
        }
    }
    printf("admit-exec-hello rounds=%d hellos=%ld", rounds, hellos);
    print_tally("wrong", &wrong_t);
    printf("\n");
    return wrong_t.n ? 1 : 0;
}

int main(int argc, char **argv)
{
    if (argc == 3 && strcmp(argv[1], "--hop") == 0) return hop(argv[0], atoi(argv[2]));
    if (argc == 3 && strcmp(argv[1], "--hello") == 0 && atoi(argv[2]) > 0) return hello_mode(argv[0], atoi(argv[2]));
    if (argc >= 2 && strcmp(argv[1], "--chain") == 0) return chain(argc, argv);
    if (argc != 2 || atoi(argv[1]) <= 0) {
        fprintf(stderr, "usage: admit_exec <rounds>\n");
        return 2;
    }
    int rounds = atoi(argv[1]);
    long longest = 0;
    int transient_rounds = 0;
    for (int r = 0; r < rounds; r++) {
        int go[2];
        if (pipe(go) != 0) {
            perror("admit_exec: pipe");
            return 2;
        }
        pid_t child = fork();
        if (child < 0) {
            perror("admit_exec: fork");
            return 2;
        }
        if (child == 0) {
            char c;
            close(go[1]);
            if (read(go[0], &c, 1) != 1) _exit(126);
            close(go[0]);
            char arg[16];
            snprintf(arg, sizeof arg, "%d", HOPS - 1);
            execl(argv[0], argv[0], "--hop", arg, (char *)NULL);
            _exit(127);
        }
        close(go[0]);
        /* As warpd does: the handle is opened before the process execs. */
        char path[64];
        snprintf(path, sizeof path, "/proc/%d/ctl", (int)child);
        int fd = open(path, O_RDONLY | O_CLOEXEC);
        if (fd < 0) {
            perror("admit_exec: open procfs handle");
            return 2;
        }
        if (write(go[1], "g", 1) != 1) {
            perror("admit_exec: write");
            return 2;
        }
        close(go[1]);
        /* Every answer in order until the child is reaped. A run of answers
         * that are not "EOK, same pid" is wrong when a right answer follows it. */
        struct tally pend = {.n = 0};
        long pending = 0, round_wrong = 0;
        int status = 0;
        for (;;) {
            procfs_info info;
            memset(&info, 0, sizeof info);
            int e = devctl(fd, DCMD_PROC_INFO, &info, sizeof info, NULL);
            if (e == EOK && info.pid == child) {
                for (int i = 0; i < pend.n; i++) count(&wrong_t, pend.k[i].err, pend.k[i].pid, pend.k[i].count);
                if (pending > longest) longest = pending;
                round_wrong += pending;
                pending = 0;
                pend.n = 0;
            } else {
                count(&pend, e, e == EOK ? info.pid : 0, 1);
                pending++;
            }
            pid_t w = waitpid(child, &status, WNOHANG);
            if (w == child) break;
            if (w < 0) {
                perror("admit_exec: waitpid");
                return 2;
            }
        }
        for (int i = 0; i < pend.n; i++) count(&exited_t, pend.k[i].err, pend.k[i].pid, pend.k[i].count);
        procfs_info info;
        memset(&info, 0, sizeof info);
        int e = devctl(fd, DCMD_PROC_INFO, &info, sizeof info, NULL);
        count(&reaped_t, e, e == EOK ? info.pid : 0, 1);
        close(fd);
        if (!WIFEXITED(status) || WEXITSTATUS(status) != 0) {
            fprintf(stderr, "admit_exec: round %d: the child did not exit 0 (status 0x%x)\n", r, status);
            return 2;
        }
        if (round_wrong) {
            transient_rounds++;
            printf("admit-exec round %d: %ld wrong answers while the child was alive\n", r, round_wrong);
        }
    }
    /* No count of all answers: they come as fast as the guest allows, so that
     * count would carry a real duration (licence 4.6(i)). */
    printf("admit-exec rounds=%d execs=%d transient_rounds=%d longest_wrong_run=%ld", rounds, rounds * HOPS,
           transient_rounds, longest);
    print_tally("wrong", &wrong_t);
    print_tally("exited", &exited_t);
    print_tally("reaped", &reaped_t);
    printf("\n");
    return transient_rounds ? 1 : 0;
}
