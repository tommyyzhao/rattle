// SPDX-License-Identifier: Apache-2.0
// Linux AArch64 ABI for the LLVM bootstrap backend. MIR system-call
// arguments are all i64, including pointers. Return negative errno directly.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <limits.h>
#include <linux/futex.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#if !defined(__linux__) || !defined(__aarch64__) || !defined(__LP64__)
#error Requires Linux AArch64 LP64
#endif

extern unsigned char rattle_main(void);
uintptr_t rattle_input_bounds[6];

_Noreturn void rattle_abort(int reason) {
    if (reason) __asm__ volatile("brk #1");
    __asm__ volatile("udf #0");
    __builtin_unreachable();
}

// Copy strings and pointer lists into the consecutive ranges required
// by std. The host may have already relocated its environment.
static char *copy(char **src, uintptr_t **list, char *text) {
    for (; *src; ++src) {
        *(*list)++ = (uintptr_t)text;
        text = stpcpy(text, *src) + 1;
    }
    *(*list)++ = 0;
    return text;
}

int main(int argc, char **argv, char **env) {
    long page = sysconf(_SC_PAGESIZE);
    if (page != 4096 && page != 16384) return 125;
    size_t count = (size_t)argc + 2, bytes = 0;
    for (char **p = argv; *p; ++p) bytes += strlen(*p) + 1;
    for (char **p = env; *p; ++p) { ++count; bytes += strlen(*p) + 1; }
    uintptr_t *list = malloc(count * sizeof(*list) + bytes);
    if (!list) rattle_abort(2);
    char *text = (char *)(list + count);
    rattle_input_bounds[0] = (uintptr_t)text;
    rattle_input_bounds[3] = (uintptr_t)list;
    text = copy(argv, &list, text);
    rattle_input_bounds[1] = (uintptr_t)text;
    rattle_input_bounds[4] = (uintptr_t)list;
    text = copy(env, &list, text);
    rattle_input_bounds[2] = (uintptr_t)text;
    rattle_input_bounds[5] = (uintptr_t)list;
    signal(SIGPIPE, SIG_IGN);
    return rattle_main();
}

void *rattle_map_pages(uint64_t size) {
    void *p = mmap(NULL, size ? size : 1, PROT_READ | PROT_WRITE,
                   MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    return p == MAP_FAILED ? NULL : p;
}

void rattle_unmap_pages(void *p, uint64_t size) {
    munmap(p, size ? size : 1);
}

void *rattle_remap_pages(void *p, uint64_t old, uint64_t size) {
    if (!old || !size || sysconf(_SC_PAGESIZE) != 4096) return NULL;
    void *q = mremap(p, old, size, MREMAP_MAYMOVE);
    return q == MAP_FAILED ? NULL : q;
}

struct start { void (*entry)(void *); void *argument; };

static void *run(void *arg) {
    struct start job = *(struct start *)arg;
    free(arg);
    job.entry(job.argument);
    return NULL;
}

unsigned char rattle_spawn(void (*entry)(void *), void *arg, uint64_t size) {
    struct start *job = malloc(sizeof(*job));
    if (!job) return 0;
    *job = (struct start){entry, arg};
    pthread_attr_t attr;
    pthread_t thread;
    if (pthread_attr_init(&attr)) { free(job); return 0; }
    int failed = pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED)
        || pthread_attr_setstacksize(&attr, size ? size : 64u << 20)
        || pthread_create(&thread, &attr, run, job);
    pthread_attr_destroy(&attr);
    if (failed) free(job);
    return !failed;
}

void rattle_wait(uint32_t *word, uint32_t expected, int timed, uint64_t ns) {
    struct timespec timeout = {ns / 1000000000, ns % 1000000000};
    syscall(SYS_futex, word, FUTEX_WAIT_PRIVATE, expected, timed ? &timeout : NULL, NULL, 0);
}

void rattle_wake(uint32_t *word, uint32_t count) {
    syscall(SYS_futex, word, FUTEX_WAKE_PRIVATE, count > INT_MAX ? INT_MAX : count, NULL, NULL, 0);
}

#define CALL(name, ...) int64_t rattle_sys_##name(__VA_ARGS__)
static int64_t answer(long result) { return result < 0 ? -errno : result; }
CALL(read, int64_t fd, int64_t buf, int64_t n) { return answer(read(fd, (void *)buf, n)); }
CALL(write, int64_t fd, int64_t buf, int64_t n) { return answer(write(fd, (void *)buf, n)); }
CALL(report, int64_t buf, int64_t n) { return rattle_sys_write(2, buf, n); }
CALL(close, int64_t fd) { return answer(close(fd)); }
CALL(exit_group, int64_t status) { _exit(status); }
CALL(getpid, void) { return getpid(); }
CALL(gettid, void) { return syscall(SYS_gettid); }
CALL(clock_gettime, int64_t clock, int64_t ts) { return answer(clock_gettime(clock, (struct timespec *)ts)); }

// The bootstrap frontend still uses the x86_64-linux std data layout.
// AArch64 has different open flags and a different struct stat.
static int open_flags(int flags) {
    int translated = flags & ~(040000 | 0100000 | 0200000 | 0400000);
    if (flags & 040000) translated |= O_DIRECT;
    if (flags & 0200000) translated |= O_DIRECTORY;
    if (flags & 0400000) translated |= O_NOFOLLOW;
    return translated; // O_LARGEFILE is implicit for LP64.
}

struct metadata {
    uint64_t dev, ino, nlink;
    uint32_t mode, uid, gid, pad;
    uint64_t rdev;
    int64_t size, blksize, blocks;
    struct timespec access, modified, changed;
    int64_t reserved[3];
};
_Static_assert(sizeof(struct metadata) == 144, "bootstrap stat layout");
_Static_assert(sizeof(struct statx) == 256, "Linux statx layout");

static void metadata(int64_t dest, const struct stat *s) {
    struct metadata result = {
        .dev = s->st_dev, .ino = s->st_ino, .nlink = s->st_nlink,
        .mode = s->st_mode, .uid = s->st_uid, .gid = s->st_gid,
        .rdev = s->st_rdev, .size = s->st_size, .blksize = s->st_blksize,
        .blocks = s->st_blocks, .access = s->st_atim, .modified = s->st_mtim,
        .changed = s->st_ctim
    };
    memcpy((void *)dest, &result, sizeof result);
}

CALL(fstat, int64_t fd, int64_t dest) {
    struct stat s;
    if (fstat(fd, &s)) return -errno;
    metadata(dest, &s);
    return 0;
}

static int path_ok(int64_t path, int64_t bytes) {
    return bytes > 0 && memchr((const void *)path, 0, bytes) != NULL;
}

CALL(newfstatat, int64_t fd, int64_t path, int64_t dest, int64_t flags, int64_t bytes) {
    struct stat s;
    if (!path_ok(path, bytes)) return -EINVAL;
    if (fstatat(fd, (const char *)path, &s, flags)) return -errno;
    metadata(dest, &s);
    return 0;
}

CALL(statx, int64_t fd, int64_t path, int64_t flags, int64_t mask, int64_t dest, int64_t bytes) {
    if (!path_ok(path, bytes)) return -EINVAL;
    return answer(syscall(SYS_statx, fd, (const char *)path, flags, mask, (void *)dest));
}

CALL(openat, int64_t fd, int64_t path, int64_t flags, int64_t mode, int64_t bytes) {
    if (!path_ok(path, bytes)) return -EINVAL;
    return answer(openat(fd, (const char *)path, open_flags(flags), (mode_t)mode));
}

CALL(unlinkat, int64_t fd, int64_t path, int64_t flags, int64_t bytes) {
    if (!path_ok(path, bytes)) return -EINVAL;
    return answer(unlinkat(fd, (const char *)path, flags));
}

CALL(getcwd, int64_t dest, int64_t capacity) {
    return answer(syscall(SYS_getcwd, (void *)dest, capacity));
}

CALL(pread64, int64_t fd, int64_t dest, int64_t size, int64_t offset) {
    return answer(pread(fd, (void *)dest, size, offset));
}

CALL(pwrite64, int64_t fd, int64_t src, int64_t size, int64_t offset) {
    return answer(pwrite(fd, (const void *)src, size, offset));
}

CALL(renameat2, int64_t fromfd, int64_t from, int64_t tofd, int64_t to, int64_t flags,
     int64_t from_size, int64_t to_size) {
    if (!path_ok(from, from_size) || !path_ok(to, to_size)) return -EINVAL;
    return answer(syscall(SYS_renameat2, fromfd, (const char *)from, tofd, (const char *)to, flags));
}

// Additional operations reached by the proof-capable compiler. Keep the
// byte counts on path arguments even when libc only consumes the string.
CALL(lseek, int64_t fd, int64_t offset, int64_t origin) {
    return answer(lseek(fd, offset, origin));
}
CALL(getdents64, int64_t fd, int64_t dest, int64_t size) {
    return answer(syscall(SYS_getdents64, fd, (void *)dest, size));
}
CALL(lstat, int64_t path, int64_t dest, int64_t bytes) {
    return rattle_sys_newfstatat(AT_FDCWD, path, dest, AT_SYMLINK_NOFOLLOW, bytes);
}
CALL(readlinkat, int64_t fd, int64_t path, int64_t dest, int64_t size, int64_t bytes) {
    if (!path_ok(path, bytes)) return -EINVAL;
    return answer(readlinkat(fd, (const char *)path, (char *)dest, size));
}
CALL(readlink, int64_t path, int64_t dest, int64_t size, int64_t bytes) {
    return rattle_sys_readlinkat(AT_FDCWD, path, dest, size, bytes);
}
CALL(mkdir, int64_t path, int64_t mode, int64_t bytes) {
    if (!path_ok(path, bytes)) return -EINVAL;
    return answer(mkdir((const char *)path, (mode_t)mode));
}
CALL(ftruncate, int64_t fd, int64_t size) { return answer(ftruncate(fd, size)); }
CALL(fsync, int64_t fd) { return answer(fsync(fd)); }
CALL(fdatasync, int64_t fd) { return answer(fdatasync(fd)); }
CALL(sched_getaffinity, int64_t pid, int64_t size, int64_t dest) {
    // Rattle expects the kernel's byte count, not libc's success status.
    return answer(syscall(SYS_sched_getaffinity, pid, size, (void *)dest));
}
CALL(nanosleep, int64_t request, int64_t remaining) {
    return answer(nanosleep((const struct timespec *)request, (struct timespec *)remaining));
}
