// SPDX-License-Identifier: Apache-2.0

// What stands in for Linux's kernel on macOS.
//
// A program from this backend asks the kernel for something with one word, `BLR X28`. X28 holds the address of
// `gate`, below. It gets a system call's number and arguments as x86-64's Linux does, with X0 to X15 for rax, rcx,
// rdx, rbx, rsp, rbp, rsi, rdi and r8 to r15, and does what Linux would by way of macOS's own library. The program
// never touches the real stack pointer, so all of this runs on the thread's ordinary stack.
//
// **This file is trusted**, as the kernel is. The proofs about the runtime say what a kernel does, and nothing but
// tests show that this does it.

// The calls that programs make, with Linux's structs and error numbers.
#define main unused_main
#define rattle_main unused_rattle_main
#include "../../../../../port-macos/rattle-arm64/src/runtime.c"
#undef main
#undef rattle_main
unsigned char unused_rattle_main(void) { return 0; }

#include <libkern/OSCacheControl.h>
#include <stdbool.h>

enum { RAX, RCX, RDX, RBX, RSP, RBP, RSI, RDI, R8, R9, R10, R11, R12, R13, R14, R15, SCRATCH, SCRATCH2, RETURN, KEEP };
typedef uint64_t registers[KEEP + 1];

#define PAGE ((uint64_t)0x4000)

#ifdef LAUNCHER
#define OWN_NAME "rattle"
#else
#define OWN_NAME "gate"
#endif
static void die(const char *why) { fprintf(stderr, OWN_NAME ": %s\n", why); abort(); }

// The program's stack for `main`. macOS gives threads a fixed stack, so its size is a choice.
static char *stack_start, *stack_end;
#define STACK ((uint64_t)1 << 30)

// Sets every register that the program can see, and goes on. `go` never returns.
__attribute__((naked, noreturn)) static void go(registers r, uint64_t pc, void *gate) {
    __asm__("mov x28, x2\n mov x29, xzr\n mov x30, x1\n mov x17, x0\n"
            "ldp x0, x1, [x17]\n ldp x2, x3, [x17, #16]\n ldp x4, x5, [x17, #32]\n ldp x6, x7, [x17, #48]\n"
            "ldp x8, x9, [x17, #64]\n ldp x10, x11, [x17, #80]\n ldp x12, x13, [x17, #96]\n ldp x14, x15, [x17, #112]\n"
            "br x30");
}

// Keeps everything but the result.
__attribute__((naked)) static void gate(void) {
    __asm__("sub sp, sp, #192\n"
            "stp x0, x1, [sp]\n stp x2, x3, [sp, #16]\n stp x4, x5, [sp, #32]\n stp x6, x7, [sp, #48]\n"
            "stp x8, x9, [sp, #64]\n stp x10, x11, [sp, #80]\n stp x12, x13, [sp, #96]\n stp x14, x15, [sp, #112]\n"
            "stp x16, x17, [sp, #128]\n str x30, [sp, #144]\n"
            "mov x0, sp\n bl _serve\n"
            "ldr x1, [sp, #8]\n ldp x2, x3, [sp, #16]\n ldp x4, x5, [sp, #32]\n ldp x6, x7, [sp, #48]\n"
            "ldp x8, x9, [sp, #64]\n ldp x10, x11, [sp, #80]\n ldp x12, x13, [sp, #96]\n ldp x14, x15, [sp, #112]\n"
            "ldp x16, x17, [sp, #128]\n ldr x30, [sp, #144]\n"
            "add sp, sp, #192\n ret");
}

// ---- Pages
//
// The program counts in pages of 4 KiB, and macOS in pages of 16. A mapping starts and ends with one of macOS's. To
// unmap all of it frees its last page too, though the program's range may end earlier.

static pthread_mutex_t ends_lock = PTHREAD_MUTEX_INITIALIZER;
static uint64_t *ends;  // of mappings that don't end with a page of macOS's, in an open hash table
static uint64_t ends_room, ends_used;

static void put_end(uint64_t end) {
    uint64_t i = end / 4096 * 0x9E3779B97F4A7C15 >> 20;
    while (ends[i % ends_room] > 1) i++;
    ends[i % ends_room] = end;
}
static void note_end(uint64_t end) {
    if (end % PAGE == 0) return;
    pthread_mutex_lock(&ends_lock);
    if (4 * (ends_used + 1) > 3 * ends_room) {
        uint64_t *old = ends, room = ends_room;
        ends_room = room ? 2 * room : 1024;
        ends = calloc(ends_room, 8);
        if (!ends) die("out of memory");
        ends_used = 0;
        for (uint64_t i = 0; i < room; i++) if (old[i] > 1) put_end(old[i]), ends_used++;
        free(old);
    }
    put_end(end);
    ends_used++;
    pthread_mutex_unlock(&ends_lock);
}
static bool forget_end(uint64_t end) {
    if (end % PAGE == 0) return false;
    pthread_mutex_lock(&ends_lock);
    bool found = false;
    if (ends_room) for (uint64_t i = end / 4096 * 0x9E3779B97F4A7C15 >> 20; ends[i % ends_room]; i++)
        if (ends[i % ends_room] == end) { ends[i % ends_room] = 1; found = true; break; }
    pthread_mutex_unlock(&ends_lock);
    return found;
}

static int64_t map(uint64_t size) {
    if (size == 0) return -22;
    if (size > (uint64_t)1 << 46) return -12;
    uint64_t bytes = (size + 4095) & ~(uint64_t)4095;
    void *p = mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (p == MAP_FAILED) return failure();
    note_end((uint64_t)p + bytes);
    return (int64_t)p;
}
static int64_t unmap(uint64_t start, uint64_t size) {
    if (start % 4096 || size == 0) return -22;
    uint64_t end = (start + size + 4095) & ~(uint64_t)4095;
    bool is_last = forget_end(end);
    uint64_t from = (start + PAGE - 1) & ~(PAGE - 1), to = (is_last ? end + PAGE - 1 : end) & ~(PAGE - 1);
    if (from < to && munmap((void *)from, to - from)) return failure();
    return 0;
}

// ---- Threads

struct child { registers r; uint64_t pc; };

static void *start_child(void *p) {
    struct child child = *(struct child *)p;
    free(p);
    go(child.r, child.pc, gate);
}

// `clone` gives the child the parent's registers, but for its result and the stack.
static int64_t start_thread(registers r) {
    struct child *child = malloc(sizeof *child);
    if (!child) return -12;
    memcpy(child->r, r, sizeof child->r);
    child->r[RAX] = 0;
    child->r[RSP] = r[RSI];
    child->pc = r[RETURN];
    pthread_attr_t attributes;
    pthread_attr_init(&attributes);
    pthread_attr_setdetachstate(&attributes, PTHREAD_CREATE_DETACHED);
    pthread_t thread;
    int failed = pthread_create(&thread, &attributes, start_child, child);
    pthread_attr_destroy(&attributes);
    if (failed) { free(child); return -11; }
    return 1;
}

// ---- The calls

static int64_t wait_for(uint32_t *word, uint32_t expected, const uint64_t *timeout) {
    int failed;
    if (!timeout) failed = os_sync_wait_on_address(word, expected, 4, OS_SYNC_WAIT_ON_ADDRESS_NONE) < 0;
    else {
        uint64_t nanoseconds = timeout[0] > UINT64_MAX / 2000000000 ? UINT64_MAX / 2 : timeout[0] * 1000000000 + timeout[1];
        failed = os_sync_wait_on_address_with_timeout(word, expected, 4, OS_SYNC_WAIT_ON_ADDRESS_NONE, OS_CLOCK_MACH_ABSOLUTE_TIME,
                                                      nanoseconds ? nanoseconds : 1) < 0;
    }
    return failed ? failure() : 0;
}

static int64_t describe_memory(uint64_t *to) {
    uint64_t bytes = 0;
    size_t size = sizeof bytes;
    sysctlbyname("hw.memsize", &bytes, &size, NULL, 0);
    memset(to, 0, 112);
    to[4] = bytes;  // `totalram`
    ((uint32_t *)to)[26] = 1;  // `mem_unit`
    return 0;
}

typedef int64_t call(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);

// What each call of the standard library does is in the file above. `make_calls.py` lists them by number.
static call *const calls[] = {
#include "calls.inc"
};

__attribute__((used)) int64_t serve(registers r) {
    uint64_t a = r[RDI], b = r[RSI], c = r[RDX], d = r[R10], e = r[R8], f = r[R9], number = r[RAX];
    switch (number) {
    case 9: return map(b);
    case 11: return unmap(a, b);
    case 13: return a == 13 && signal(SIGPIPE, SIG_IGN) == SIG_ERR ? failure() : 0;
    // Linux looks at the mask, which says whether the stack may grow this far, and then refuses the request.
    case 14: return b >= (uint64_t)stack_start && b < (uint64_t)stack_end ? -22 : -14;
    case 16: switch ((uint32_t)b) {
        case 0x5413: return rattle_sys_ioctl_tiocgwinsz((int64_t)a, (int64_t)b, (void *)c);
        case 0x541B: return rattle_sys_ioctl_fionread((int64_t)a, (int64_t)b, (void *)c);
        case 0x5421: return rattle_sys_ioctl_fionbio((int64_t)a, (int64_t)b, (void *)c);
        default: return -25;
    }
    case 24: sched_yield(); return 0;
    case 25: return -12;  // macOS can't move pages. A program has to cope with a refusal.
    case 28: return 0;  // Advice. What it discards is unmapped next.
    case 45: return e ? rattle_sys_recvfrom((int64_t)a, (void *)b, c, (int64_t)d, (void *)e, (void *)f)
                      : rattle_sys_recvfrom_no_address((int64_t)a, (void *)b, c, (int64_t)d);
    case 54: return set_option((int64_t)a, (int64_t)b, (int64_t)c, (void *)d, (int64_t)e);
    case 55: return get_option((int64_t)a, (int64_t)b, (int64_t)c, (void *)d, (void *)e);
    case 56: return start_thread(r);
    case 60: pthread_exit(NULL);
    case 72: switch ((uint32_t)b) {
        case 0: return rattle_sys_fcntl_dupfd((int64_t)a, (int64_t)b, (int64_t)c);
        case 1: return rattle_sys_fcntl_getfd((int64_t)a, (int64_t)b);
        case 2: return rattle_sys_fcntl_setfd((int64_t)a, (int64_t)b, (int64_t)c);
        case 3: return rattle_sys_fcntl_getfl((int64_t)a, (int64_t)b);
        case 1030: return rattle_sys_fcntl_dupfd_cloexec((int64_t)a, (int64_t)b, (int64_t)c);
        default: return -22;
    }
    case 97: ((uint64_t *)b)[0] = ((uint64_t *)b)[1] = STACK; return a == 3 ? 0 : -22;
    case 99: return describe_memory((uint64_t *)a);
    case 202:
        if (b == 128) return wait_for((uint32_t *)a, (uint32_t)c, (uint64_t *)d);
        if (b == 129) { rattle_wake((uint32_t *)a, (uint32_t)c); return (int64_t)c; }
        return -38;
    case 288: return rattle_sys_accept4((int64_t)a, (void *)b, (void *)c, (int64_t)d);
    case 328: return rattle_sys_writev((int64_t)a, (void *)b, (int64_t)c);  // Where the file is, with no flags.
    case 231: exit((int)(a & 255));
    }
    if (number < sizeof calls / sizeof *calls && calls[number]) return calls[number](a, b, c, d, e, f);
    fprintf(stderr, OWN_NAME ": the program made system call %llu, which has no counterpart here\n", number);
    return -38;
}

// ---- Loading
//
// The linker writes a static ELF file for x86-64's Linux, with A64 in it. Its segments lie on pages of macOS's.

struct elf { uint8_t id[16]; uint16_t type, machine; uint32_t version; uint64_t entry, segments, sections; uint32_t flags; uint16_t size, segment_size, segment_count; };
struct segment { uint32_t type, flags; uint64_t offset, address, physical, file_size, size, align; };

#ifndef LAUNCHER
static uint64_t load(const char *path) {
    int fd = open(path, O_RDONLY);
    struct stat st;
    if (fd < 0 || fstat(fd, &st)) die("can't open the program");
    const uint8_t *file = mmap(NULL, (size_t)st.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
    if (file == MAP_FAILED) die("can't read the program");
    close(fd);
    const struct elf *elf = (const void *)file;
    if (memcmp(elf->id, "\177ELF\2\1", 6) || elf->type != 3) die("this is no program of ours");
    const struct segment *all = (const void *)(file + elf->segments);
    uint64_t size = 0;
    for (int i = 0; i < elf->segment_count; i++) if (all[i].type == 1 && all[i].address + all[i].size > size) size = all[i].address + all[i].size;
    size = (size + PAGE - 1) & ~(PAGE - 1);
    char *base = mmap(NULL, size, PROT_NONE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (base == MAP_FAILED) die("no room for the program");
    for (int i = 0; i < elf->segment_count; i++) {
        struct segment s = all[i];
        if (s.type != 1) continue;
        if (s.address % PAGE) die("a segment doesn't start with a page");
        bool runs = s.flags & 1;
        // Memory for code can't replace other memory, so it goes in a hole.
        if (runs) munmap(base + s.address, (s.size + PAGE - 1) & ~(PAGE - 1));
        void *at = mmap(base + s.address, (s.size + PAGE - 1) & ~(PAGE - 1), runs ? PROT_READ | PROT_WRITE | PROT_EXEC : PROT_READ | PROT_WRITE,
                        MAP_PRIVATE | MAP_ANON | (runs ? MAP_JIT : MAP_FIXED), -1, 0);
        if (at != base + s.address) die("can't map a segment");
        if (runs) pthread_jit_write_protect_np(0);
        memcpy(at, file + s.offset, s.file_size);
        if (runs) { pthread_jit_write_protect_np(1); sys_icache_invalidate(at, s.file_size); }
        else if (!(s.flags & 2)) mprotect(at, s.size, PROT_READ);
    }
    return (uint64_t)base + elf->entry;
}
#endif

// Lays out the first stack as Linux does: the strings on top, and below them the count, the two lists of addresses and
// an empty auxiliary vector.
static uint64_t *first_stack(char **args, char **env) {
    stack_start = mmap(NULL, STACK, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    if (stack_start == MAP_FAILED) die("no room for the stack");
    stack_end = stack_start + STACK;
    size_t count = 0, bytes = 0, words = 5;
    for (char **p = args; *p; p++) count++, words++, bytes += strlen(*p) + 1;
    for (char **p = env; *p; p++) words++, bytes += strlen(*p) + 1;
    char *text = stack_end - 64 - bytes;
    uint64_t *sp = (uint64_t *)(((uint64_t)text - 8 * words) & ~(uint64_t)15), *to = sp;
    *to++ = count;
    for (int list = 0; list < 2; list++) {
        for (char **p = list ? env : args; *p; p++) { *to++ = (uint64_t)text; text = stpcpy(text, *p) + 1; }
        *to++ = 0;
    }
    to[0] = to[1] = 0;
    return sp;
}

#ifdef LAUNCHER
// The compiler puts this file in each executable, beside the program. macOS has mapped the program's segments, as the
// linker laid them out, and the first starts with the ELF header.
#include <mach-o/dyld.h>
#include <mach-o/ldsyms.h>
static uint64_t load(void) {
    const struct mach_header_64 *own = &_mh_execute_header;
    const struct load_command *at = (const void *)(own + 1);
    for (uint32_t i = 0; i < own->ncmds; i++, at = (const void *)((const char *)at + at->cmdsize)) {
        const struct segment_command_64 *s = (const void *)at;
        if (at->cmd != LC_SEGMENT_64 || strcmp(s->segname, "__RATTLE_CONST")) continue;
        uint64_t base = s->vmaddr + (uint64_t)_dyld_get_image_vmaddr_slide(0);
        return base + ((const struct elf *)base)->entry;
    }
    die("this executable has no program");
    return 0;
}
int main(int argc, char **argv, char **env) {
    registers r = {0};
    uint64_t entry = load();
    r[RSP] = (uint64_t)first_stack(argv, env);
    go(r, entry, gate);
}
#else
int main(int argc, char **argv, char **env) {
    if (argc < 2) die("usage: gate PROGRAM [ARGUMENT]...");
    registers r = {0};
    uint64_t entry = load(argv[1]);
    r[RSP] = (uint64_t)first_stack(argv + 1, env);
    go(r, entry, gate);
}
#endif
