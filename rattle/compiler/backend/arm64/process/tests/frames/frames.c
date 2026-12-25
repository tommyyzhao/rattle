// SPDX-License-Identifier: Apache-2.0
//
// How much stack each function of libSystem that a program may call uses below SP, and whether it keeps X19 to X28
// and D8 to D15, as `../../src/Calls.antt` and `../../src/Theorem.antt`'s `frame_room_bound` say. Each call does real
// work where it can: a file that exists, a socket that is connected, a directory with entries.
#include <copyfile.h>
#include <sched.h>
#include <sys/random.h>
#include <errno.h>
#include <fcntl.h>
#include <libproc.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/attr.h>
#include <sys/event.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <termios.h>
#include <time.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <unistd.h>

long measure(void *function, const long arguments[8], void *stack_top, long *changed);

#define ROOM (1 << 20)
#define BOUND 16384
static unsigned char *stack;
static int failures = 0;
static long deepest = 0;

static void try(const char *name, void *function, long a0, long a1, long a2, long a3, long a4, long a5, long s0, long s1) {
    long arguments[8] = {a0, a1, a2, a3, a4, a5, s0, s1};
    memset(stack, 0xa5, ROOM);
    unsigned char *top = stack + ROOM - 64;
    long changed = 0;
    long result = measure(function, arguments, top, &changed);
    // The trampoline keeps 32 bytes of its own at the top: the caller's SP, then the two arguments on the stack.
    unsigned char *sp = top - 32;
    long used = 0;
    for (unsigned char *at = stack; at < sp; at++) {
        if (*at != 0xa5) { used = sp - at; break; }
    }
    if (used > deepest) deepest = used;
    // The arguments on the stack are the function's to change, by Apple's convention, but the model says that
    // nothing at SP or above changes.
    long kept[2];
    memcpy(kept, sp, sizeof kept);
    int args_changed = kept[0] != s0 || kept[1] != s1;
    if (args_changed) printf("%-22s changed its arguments on the stack\n", name);
    int bad = used > BOUND || changed != 0 || args_changed;
    if (bad) failures++;
    printf("%-22s %6ld bytes  result %-6ld %s%s\n", name, used, result, changed ? "changed callee-saved " : "",
           used > BOUND ? "OVER THE BOUND" : "");
}

#define T(name, fn, ...) try(name, (void *)(fn), __VA_ARGS__)
#define L(x) ((long)(x))

int main(void) {
    stack = mmap(0, ROOM, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (stack == MAP_FAILED) return 2;
    char dir[] = "/tmp/frames.XXXXXX";
    if (!mkdtemp(dir)) return 2;
    if (chdir(dir)) return 2;
    int d = open(".", O_RDONLY | O_DIRECTORY);
    static char buffer[65536], other[65536];
    memset(buffer, 'x', sizeof buffer);
    for (int i = 0; i < 20; i++) { char n[16]; snprintf(n, sizeof n, "f%d", i); close(open(n, O_CREAT | O_WRONLY, 0644)); }

    T("openat", openat, AT_FDCWD, L("data"), O_CREAT | O_RDWR | O_CLOEXEC | O_NOCTTY, 0, 0, 0, 0644, 0);
    int f = open("data", O_RDWR);
    T("write", write, f, L(buffer), sizeof buffer, 0, 0, 0, 0, 0);
    T("pwrite", pwrite, f, L(buffer), 4096, 4096, 0, 0, 0, 0);
    T("lseek", lseek, f, 0, SEEK_SET, 0, 0, 0, 0, 0);
    T("read", read, f, L(other), sizeof other, 0, 0, 0, 0, 0);
    T("pread", pread, f, L(other), 4096, 100, 0, 0, 0, 0);
    struct stat st;
    T("fstat", fstat, f, L(&st), 0, 0, 0, 0, 0, 0);
    T("fstatat", fstatat, AT_FDCWD, L("data"), L(&st), 0, 0, 0, 0, 0);
    T("fsync", fsync, f, 0, 0, 0, 0, 0, 0, 0);
    T("ftruncate", ftruncate, f, 1000, 0, 0, 0, 0, 0, 0);
    T("flock", flock, f, LOCK_EX, 0, 0, 0, 0, 0, 0);
    T("fchmod", fchmod, f, 0600, 0, 0, 0, 0, 0, 0);
    T("fchmodat", fchmodat, AT_FDCWD, L("data"), 0644, 0, 0, 0, 0, 0);
    T("fchown", fchown, f, getuid(), getgid(), 0, 0, 0, 0, 0);
    T("fchownat", fchownat, AT_FDCWD, L("data"), getuid(), getgid(), 0, 0, 0, 0);
    struct timespec times[2] = {{0, UTIME_NOW}, {0, UTIME_NOW}};
    T("futimens", futimens, f, L(times), 0, 0, 0, 0, 0, 0);
    T("utimensat", utimensat, AT_FDCWD, L("data"), L(times), 0, 0, 0, 0, 0);
    T("fcntl getfl", fcntl, f, F_GETFL, 0, 0, 0, 0, 0, 0);
    T("fcntl setfd", fcntl, f, F_SETFD, 0, 0, 0, 0, FD_CLOEXEC, 0);
    T("fcntl getpath", fcntl, f, F_GETPATH, 0, 0, 0, 0, L(other), 0);
    T("fcntl fullfsync", fcntl, f, F_FULLFSYNC, 0, 0, 0, 0, 0, 0);
    T("fcntl dupfd_cloexec", fcntl, f, F_DUPFD_CLOEXEC, 0, 0, 0, 0, 10, 0);
    T("mkdirat", mkdirat, AT_FDCWD, L("sub"), 0755, 0, 0, 0, 0, 0);
    T("symlinkat", symlinkat, L("data"), AT_FDCWD, L("link"), 0, 0, 0, 0, 0);
    T("readlinkat", readlinkat, AT_FDCWD, L("link"), L(other), 4096, 0, 0, 0, 0);
    T("linkat", linkat, AT_FDCWD, L("data"), AT_FDCWD, L("hard"), 0, 0, 0, 0);
    T("renameat", renameat, AT_FDCWD, L("hard"), AT_FDCWD, L("hard2"), 0, 0, 0, 0);
    T("renameatx_np", renameatx_np, AT_FDCWD, L("hard2"), AT_FDCWD, L("hard3"), 0, 0, 0, 0);
    T("unlinkat", unlinkat, AT_FDCWD, L("hard3"), 0, 0, 0, 0, 0, 0);
    int copy = open("copy", O_CREAT | O_RDWR, 0644);
    T("fcopyfile_data", fcopyfile, f, copy, 0, COPYFILE_DATA, 0, 0, 0, 0);
    struct attrlist attributes = {ATTR_BIT_MAP_COUNT, 0, ATTR_CMN_RETURNED_ATTRS | ATTR_CMN_NAME | ATTR_CMN_OBJTYPE, 0, 0, 0, 0};
    T("getattrlistbulk", getattrlistbulk, d, L(&attributes), L(other), sizeof other, 0, 0, 0, 0);
    T("fchdir", fchdir, d, 0, 0, 0, 0, 0, 0, 0);
    T("chdir", chdir, L(dir), 0, 0, 0, 0, 0, 0, 0);
    int pipes[2];
    T("pipe", pipe, L(pipes), 0, 0, 0, 0, 0, 0, 0);
    write(pipes[1], "hi", 2);
    struct pollfd polled[2] = {{pipes[0], POLLIN, 0}, {pipes[1], POLLOUT, 0}};
    T("poll", poll, L(polled), 2, 0, 0, 0, 0, 0, 0);
    T("kqueue", kqueue, 0, 0, 0, 0, 0, 0, 0, 0);
    int k = kqueue();
    struct kevent change, event;
    EV_SET(&change, pipes[0], EVFILT_READ, EV_ADD, 0, 0, 0);
    T("kevent_change", kevent, k, L(&change), 1, 0, 0, 0, 0, 0);
    struct timespec zero = {0, 0};
    T("kevent", kevent, k, 0, 0, L(&event), 1, L(&zero), 0, 0);
    int t = isatty(0) ? 0 : -1;
    struct termios term;
    T("ioctl tiocgeta", ioctl, t, TIOCGETA, 0, 0, 0, 0, L(&term), 0);
    int on = 1;
    T("ioctl fionbio", ioctl, pipes[0], FIONBIO, 0, 0, 0, 0, L(&on), 0);

    T("socket", socket, AF_INET, SOCK_STREAM, 0, 0, 0, 0, 0, 0);
    int server = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in at = {sizeof at, AF_INET, 0, {htonl(INADDR_LOOPBACK)}, {0}};
    T("setsockopt", setsockopt, server, SOL_SOCKET, SO_REUSEADDR, L(&on), sizeof on, 0, 0, 0);
    T("bind", bind, server, L(&at), sizeof at, 0, 0, 0, 0, 0);
    T("listen", listen, server, 4, 0, 0, 0, 0, 0, 0);
    socklen_t size = sizeof at;
    T("getsockname", getsockname, server, L(&at), L(&size), 0, 0, 0, 0, 0);
    int client = socket(AF_INET, SOCK_STREAM, 0);
    T("connect", connect, client, L(&at), sizeof at, 0, 0, 0, 0, 0);
    socklen_t size2 = sizeof at;
    struct sockaddr_in peer;
    T("accept", accept, server, L(&peer), L(&size2), 0, 0, 0, 0, 0);
    int value = 0; socklen_t value_size = sizeof value;
    T("getsockopt", getsockopt, client, SOL_SOCKET, SO_ERROR, L(&value), L(&value_size), 0, 0, 0);
    T("setsockopt nodelay", setsockopt, client, IPPROTO_TCP, TCP_NODELAY, L(&on), sizeof on, 0, 0, 0);
    size2 = sizeof peer;
    T("getpeername", getpeername, client, L(&peer), L(&size2), 0, 0, 0, 0, 0);
    T("sendto", sendto, client, L(buffer), 1000, 0, 0, 0, 0, 0);
    T("shutdown", shutdown, client, SHUT_WR, 0, 0, 0, 0, 0, 0);
    int datagrams = socket(AF_INET, SOCK_DGRAM, 0);
    struct sockaddr_in any = {sizeof any, AF_INET, 0, {htonl(INADDR_LOOPBACK)}, {0}};
    bind(datagrams, (struct sockaddr *)&any, sizeof any);
    socklen_t any_size = sizeof any;
    getsockname(datagrams, (struct sockaddr *)&any, &any_size);
    sendto(datagrams, "x", 1, 0, (struct sockaddr *)&any, sizeof any);
    socklen_t from_size = sizeof peer;
    T("recvfrom", recvfrom, datagrams, L(other), 100, 0, L(&peer), L(&from_size), 0, 0);
    int pair[2];
    T("socketpair", socketpair, AF_UNIX, SOCK_STREAM, 0, L(pair), 0, 0, 0, 0);

    T("getentropy", getentropy, L(other), 256, 0, 0, 0, 0, 0, 0);
    struct timespec now;
    T("clock_gettime", clock_gettime, CLOCK_MONOTONIC, L(&now), 0, 0, 0, 0, 0, 0);
    struct timespec short_sleep = {0, 1000};
    T("nanosleep", nanosleep, L(&short_sleep), 0, 0, 0, 0, 0, 0, 0);
    T("getpid", getpid, 0, 0, 0, 0, 0, 0, 0, 0);
    T("getuid", getuid, 0, 0, 0, 0, 0, 0, 0, 0);
    T("sysconf", sysconf, _SC_NPROCESSORS_ONLN, 0, 0, 0, 0, 0, 0, 0);
    T("proc_pidpath", proc_pidpath, getpid(), L(other), PROC_PIDPATHINFO_MAXSIZE, 0, 0, 0, 0, 0);
    sigset_t set; sigemptyset(&set); sigaddset(&set, SIGUSR1);
    T("sigprocmask_block", sigprocmask, SIG_BLOCK, L(&set), 0, 0, 0, 0, 0, 0);
    T("close", close, copy, 0, 0, 0, 0, 0, 0, 0);

    // The runtime's own, but `_exit` and the threads'.
    T("__error", __error, 0, 0, 0, 0, 0, 0, 0, 0);
    T("mmap", mmap, 0, 1 << 20, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0, 0, 0);
    void *mapped = mmap(0, 1 << 20, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    T("munmap", munmap, L(mapped), 1 << 20, 0, 0, 0, 0, 0, 0);
    T("sched_yield", sched_yield, 0, 0, 0, 0, 0, 0, 0, 0);
    T("signal", signal, SIGPIPE, L(SIG_IGN), 0, 0, 0, 0, 0, 0);
    struct rlimit limit;
    T("getrlimit", getrlimit, RLIMIT_STACK, L(&limit), 0, 0, 0, 0, 0, 0);

    printf("deepest: %ld bytes, of %d allowed; %d failed\n", deepest, BOUND, failures);
    return failures != 0;
}
