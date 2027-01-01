// SPDX-License-Identifier: Apache-2.0
// Optional Linux fast path for dev.sh. The shell selects the dependency set.
// Requires a trusted private cache and stable inputs, just like dev.sh.
#define _GNU_SOURCE
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static void fail(const char *what) {
    perror(what);
    exit(2);
}

static char *join(const char *dir, const char *name) {
    char *path;
    if (asprintf(&path, "%s/%s", dir, name) < 0) fail("asprintf");
    return path;
}

static void stamp(FILE *key, const char *path, int source) {
    struct stat s;
    if (stat(path, &s)) fail(path);
    fprintf(key, "%zu:%s:%lu:%lu:%ld:%ld:%ld:%ld:%ld\n", strlen(path), path,
            (unsigned long)s.st_dev, (unsigned long)s.st_ino, (long)s.st_size,
            s.st_ctim.tv_sec, s.st_ctim.tv_nsec, s.st_mtim.tv_sec, s.st_mtim.tv_nsec);
    if (source) {
        FILE *file = fopen(path, "rb");
        if (!file) fail(path);
        char buf[16384];
        size_t n;
        while ((n = fread(buf, 1, sizeof buf, file))) {
            if (fwrite(buf, 1, n, key) != n) fail("cache key");
        }
        if (ferror(file) || fclose(file)) fail(path);
    }
}

static int matches(const char *path, const char *key, size_t len) {
    FILE *old = fopen(path, "rb");
    if (!old) return 0;
    char buf[16384];
    while (len) {
        size_t n = len < sizeof buf ? len : sizeof buf;
        if (fread(buf, 1, n, old) != n || memcmp(buf, key, n)) break;
        key += n;
        len -= n;
    }
    int equal = !len && fgetc(old) == EOF && !ferror(old);
    fclose(old);
    return equal;
}

int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "--probe")) {
        puts("rattle-dev-check-v1");
        return 0;
    }
    if (argc < 6) return 2;
    char *cache = argv[1], *kit = argv[2], *name = argv[3];
    char *front = join(kit, "front"), *image = join(kit, "rattle-compiler.elf");
    char *core = join(kit, "core.rti"), *std = join(kit, "std.rti");
    char *record = join(cache, "check"), *key = NULL;
    size_t len = 0;
    FILE *stream = open_memstream(&key, &len);
    if (!stream) fail("open_memstream");
    fprintf(stream, "native-check-v1:%zu:%s\n", strlen(name), name);
    stamp(stream, argv[0], 0);
    stamp(stream, argv[4], 0);
    stamp(stream, front, 0);
    if (!access(image, F_OK)) stamp(stream, image, 0);
    else if (errno != ENOENT) fail(image);
    stamp(stream, core, 0);
    stamp(stream, std, 0);
    for (int i = 5; i < argc; ++i) stamp(stream, argv[i], 1);
    if (ferror(stream) || fclose(stream)) fail("cache key");
    if (matches(record, key, len)) return 0;

    char *dir = join(cache, "check.XXXXXX");
    if (!mkdtemp(dir)) fail(dir);
    char *mir = join(dir, "out.mir"), *tmp = join(dir, "key");
    FILE *log = tmpfile();
    if (!log) fail("tmpfile");
    pid_t child = fork();
    if (child < 0) fail("fork");
    if (!child) {
        if (dup2(fileno(log), 1) < 0 || dup2(fileno(log), 2) < 0) _exit(2);
        execl(front, front, "mir", "--target", "aarch64-linux", "--library-crates",
              "core,os,access,heap,global,alloc,std", "--crate-name", name,
              "--interface", core, "--interface", std, "--output", mir, argv[5], (char *)NULL);
        perror(front);
        _exit(2);
    }
    int status;
    while (waitpid(child, &status, 0) < 0) if (errno != EINTR) fail("waitpid");
    int code = WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
    if (fseek(log, 0, SEEK_SET)) fail("diagnostics");
    char buf[16384];
    size_t n;
    int silent = 1;
    while ((n = fread(buf, 1, sizeof buf, log))) {
        silent = 0;
        if (fwrite(buf, 1, n, stderr) != n) fail("stderr");
    }
    if (ferror(log)) fail("diagnostics");
    if (!code && silent) {
        FILE *out = fopen(tmp, "wb");
        if (!out || fwrite(key, 1, len, out) != len || fclose(out) || rename(tmp, record))
            fail(record);
    }
    unlink(mir);
    rmdir(dir);
    return code;
}
