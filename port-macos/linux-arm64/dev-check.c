// SPDX-License-Identifier: Apache-2.0
// Optional Linux fast path for dev.sh. Either driver can select flat modules.
// Requires a trusted private cache and stable inputs, just like dev.sh.
#define _GNU_SOURCE
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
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

// Accept the same conservative flat-module subset as dev.sh. For all
// other projects delegate to the ordinary driver without guessing inputs.
static char *read_source(const char *path) {
    struct stat s;
    if (lstat(path, &s) || !S_ISREG(s.st_mode) || s.st_size < 0 ||
        s.st_size > 1024 * 1024) return NULL;
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    size_t n = s.st_size;
    char *buf = malloc(n + 1);
    if (!buf) fail("source");
    int valid = fread(buf, 1, n, f) == n && fgetc(f) == EOF &&
                !ferror(f) && !memchr(buf, 0, n);
    if (fclose(f) || !valid) { free(buf); return NULL; }
    buf[n] = 0;
    return buf;
}

static int flat(const char *s) {
    return s && !strstr(s, "mod") && !strstr(s, "include") &&
           !strstr(s, "env!") && !strstr(s, "path") && !strstr(s, "macro");
}

static int collect(char **args, int capacity) {
    char *s = read_source("main.rt");
    if (!s) return 0;
    int count = 6;
    const char *letters = "_abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ";
    while (!strncmp(s, "mod ", 4)) {
        s += 4;
        if (!*s || !strchr(letters, *s) || count >= capacity) return 0;
        size_t len = strspn(s, "_abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789");
        if (len > 250 || strncmp(s + len, ";\n", 2)) return 0;
        char *name = strndup(s, len);
        struct stat st;
        if (!name || !lstat(name, &st) || errno != ENOENT) return 0;
        if (asprintf(&args[count], "./%s.rt", name) < 0) fail("module");
        free(name);
        char *body = read_source(args[count++]);
        if (!flat(body)) return 0;
        free(body);
        s += len + 2;
    }
    return flat(s) ? count : 0;
}

static int direct(char **args, int capacity, char **argv) {
    char *kit = strdup(argv[0]);
    if (!kit) fail("driver");
    char *slash = strrchr(kit, '/');
    if (!slash) return 0;  // Require an explicit path to the installed driver.
    if (slash == kit) slash[1] = 0;
    else *slash = 0;
    char *script = join(kit, "dev.sh"), *cache = getenv("RATTLE_DEV_CACHE");
    struct stat st;
    if (!strcmp(argv[1], "check") && !strcmp(argv[2], "main.rt") &&
        cache && !stat(cache, &st) && S_ISDIR(st.st_mode)) {
        struct rlimit limit;
        if (!getrlimit(RLIMIT_STACK, &limit) && limit.rlim_max >= 67108864) {
            limit.rlim_cur = 67108864;
            if (!setrlimit(RLIMIT_STACK, &limit)) {
                args[0] = argv[0]; args[1] = cache; args[2] = kit;
                args[3] = "main"; args[4] = script; args[5] = argv[2];
                int count = collect(args, capacity);
                if (count) return count;
            }
        }
    }
    execl(script, script, argv[1], argv[2], (char *)NULL);
    fail(script);
    return 0;
}

int main(int argc, char **argv) {
    char *args[134];
    if (argc == 3) {
        argc = direct(args, 134, argv);
        argv = args;
    }
    if (argc == 2 && !strcmp(argv[1], "--probe")) {
        puts("rattle-dev-check-v1");
        return 0;
    }
    if (argc < 6) return 2;
    char *cache = argv[1], *kit = argv[2], *name = argv[3];
    char *front = join(kit, "front"), *image = join(kit, "rattle-compiler.elf");
    char *core = join(kit, "core.rti"), *std = join(kit, "std.rti");
    char *core_layout = join(kit, "core.rtc"), *std_layout = join(kit, "std.rtc");
    char *record = join(cache, "check"), *key = NULL;
    size_t len = 0;
    FILE *stream = open_memstream(&key, &len);
    if (!stream) fail("open_memstream");
    fprintf(stream, "native-check-v2:%zu:%s\n", strlen(name), name);
    stamp(stream, argv[0], 0);
    stamp(stream, argv[4], 0);
    stamp(stream, front, 0);
    if (!access(image, F_OK)) stamp(stream, image, 0);
    else if (errno != ENOENT) fail(image);
    stamp(stream, core, 0);
    stamp(stream, std, 0);
    stamp(stream, core_layout, 0);
    stamp(stream, std_layout, 0);
    for (int i = 5; i < argc; ++i) stamp(stream, argv[i], 1);
    if (ferror(stream) || fclose(stream)) fail("cache key");
    if (matches(record, key, len)) return 0;

    FILE *log = tmpfile();
    if (!log) fail("tmpfile");
    pid_t child = fork();
    if (child < 0) fail("fork");
    if (!child) {
        if (dup2(fileno(log), 1) < 0 || dup2(fileno(log), 2) < 0) _exit(2);
        execl(front, front, "mir", "--target", "aarch64-linux", "--library-crates",
              "core,os,access,heap,global,alloc,std", "--crate-name", name,
              "--interface", core, "--interface", std,
              "--codegen-interface", core_layout, "--codegen-interface", std_layout,
              "--output", "/dev/null", argv[5], (char *)NULL);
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
        char *tmp = join(cache, "check.XXXXXX");
        int fd = mkstemp(tmp);
        if (fd < 0) fail(tmp);
        FILE *out = fdopen(fd, "wb");
        if (!out || fwrite(key, 1, len, out) != len || fclose(out) || rename(tmp, record)) {
            int saved = errno;
            unlink(tmp);
            errno = saved;
            fail(record);
        }
    }
    return code;
}
