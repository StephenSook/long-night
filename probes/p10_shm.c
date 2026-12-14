/* P10 probe, part 2: can a server give one client a read-only mapping of a
 * shared page with shm_create_handle()?
 *
 * Parent = server: SHM_ANON object, mapped read-write, writes a value.
 * Child = client: opens the handle read-only, maps it PROT_READ, sees updates,
 * and is refused write access three ways. A third handle made for the child is
 * tried by the parent to check the handle is bound to one process.
 */
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>

/* Closes the pipe to the child, so a child still reading it goes on, and waits
 * for it. Returns rc, or 6 if rc is 0 and the child did not end with status 0. */
static int child_status(pid_t pid, int to_child, int rc)
{
    int status = 0;
    close(to_child);
    if (waitpid(pid, &status, 0) != pid) printf("server: waitpid failed: %s\n", strerror(errno));
    else if (WIFEXITED(status) && WEXITSTATUS(status) == 0) return rc;
    else printf("server: the client ended early, status %#x\n", (unsigned)status);
    return rc != 0 ? rc : 6;
}

int main(void)
{
    int to_child[2], to_parent[2];
    setvbuf(stdout, NULL, _IONBF, 0); /* the child leaves with _exit(), so nothing may sit in a buffer */
    if (pipe(to_child) || pipe(to_parent)) return 2;
    int fd = shm_open(SHM_ANON, O_RDWR | O_CREAT, 0600);
    if (fd < 0 || ftruncate(fd, 4096) != 0) {
        printf("server: shm_open/ftruncate failed: %s\n", strerror(errno));
        return 1;
    }
    volatile uint64_t *w = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (w == MAP_FAILED) {
        printf("server: mmap failed: %s\n", strerror(errno));
        return 1;
    }
    w[0] = 0x1111;

    pid_t pid = fork();
    if (pid == -1) {
        printf("server: fork failed: %s\n", strerror(errno));
        return 1;
    }
    if (pid == 0) {
        /* Each side closes the ends it does not use, so when one exits early the
         * other's read returns instead of waiting for ever. */
        close(to_child[1]);
        close(to_parent[0]);
        shm_handle_t h[2];
        if (read(to_child[0], h, sizeof h) != sizeof h) _exit(3);
        int f = shm_open_handle(h[0], O_RDONLY);
        printf("client: shm_open_handle(h0, O_RDONLY) -> %s\n", f >= 0 ? "ok" : strerror(errno));
        if (f < 0) _exit(4);
        volatile uint64_t *r = mmap(NULL, 4096, PROT_READ, MAP_SHARED, f, 0);
        printf("client: mmap PROT_READ -> %s, value=%#llx\n", r != MAP_FAILED ? "ok" : strerror(errno),
               r != MAP_FAILED ? (unsigned long long)r[0] : 0ULL);
        if (r == MAP_FAILED) _exit(7);
        char go = 'g';
        if (write(to_parent[1], &go, 1) != 1) _exit(5);
        if (read(to_child[0], &go, 1) != 1) _exit(6);
        printf("client: after server update value=%#llx\n", (unsigned long long)r[0]);
        void *rw = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, f, 0);
        printf("client: mmap PROT_WRITE on read-only fd -> %s\n", rw == MAP_FAILED ? strerror(errno) : "ALLOWED");
        int mp = mprotect((void *)r, 4096, PROT_READ | PROT_WRITE);
        printf("client: mprotect(PROT_WRITE) on read mapping -> %s\n", mp == -1 ? strerror(errno) : "ALLOWED");
        int f2 = shm_open_handle(h[1], O_RDWR);
        printf("client: shm_open_handle(h1 made O_RDONLY, asked O_RDWR) -> %s\n", f2 >= 0 ? "ALLOWED" : strerror(errno));
        int f3 = shm_open_handle(h[0], O_RDONLY);
        printf("client: reuse h0 a second time -> %s\n", f3 >= 0 ? "ok (reusable)" : strerror(errno));
        _exit(0);
    }
    close(to_child[0]);
    close(to_parent[1]);
    signal(SIGPIPE, SIG_IGN); /* a child that is gone shows up as a failed write, and its status below */
    shm_handle_t h[3];
    int r0 = shm_create_handle(fd, pid, O_RDONLY, &h[0], 0);
    int r1 = shm_create_handle(fd, pid, O_RDONLY, &h[1], 0);
    int r2 = shm_create_handle(fd, pid, O_RDONLY, &h[2], 0);
    printf("server: shm_create_handle x3 for pid %d O_RDONLY rc=%d,%d,%d\n", (int)pid, r0, r1, r2);
    fflush(stdout);
    char go;
    if (r0 != 0 || r1 != 0 || r2 != 0) {
        printf("server: shm_create_handle failed: %s\n", strerror(errno));
        return child_status(pid, to_child[1], 3);
    }
    if (write(to_child[1], h, 2 * sizeof h[0]) != (ssize_t)(2 * sizeof h[0])) return child_status(pid, to_child[1], 3);
    if (read(to_parent[0], &go, 1) != 1) return child_status(pid, to_child[1], 4);
    /* The child is alive and has its mapping: try its third handle from the wrong process. */
    int fo = shm_open_handle(h[2], O_RDONLY);
    printf("server: open a handle made for pid %d from pid %d (target alive) -> %s\n", (int)pid, (int)getpid(),
           fo >= 0 ? "ALLOWED" : strerror(errno));
    w[0] = 0x2222;
    if (write(to_child[1], &go, 1) != 1) return child_status(pid, to_child[1], 5);
    return child_status(pid, to_child[1], 0);
}
