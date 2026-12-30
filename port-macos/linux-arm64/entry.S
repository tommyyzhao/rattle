// SPDX-License-Identifier: Apache-2.0
// Code prepended to the linker entry point. Rattle's A64 assembler keeps
// the virtual registers in x0..x15 and calls x28 for every Syscall.
.text
    // Walk envp to the auxiliary vector, before making any mappings.
    ldr x16, [sp]
    add x16, sp, x16, lsl #3
    add x16, x16, #16
.Lenv:
    ldr x17, [x16], #8
    cbnz x17, .Lenv
.Laux:
    ldp x0, x1, [x16], #16
    cbz x0, .Lunsupported
    cmp x0, #6              // AT_PAGESZ
    b.ne .Laux
    cmp x1, #4096
    b.eq .Lready
    cmp x1, #16384
    b.eq .Lready
.Lunsupported:
    mov x0, #126
    mov x8, #94
    svc #0
    brk #0
.Lready:
    mov x4, sp
    adr x28, .Lsyscall
    b .Lstart

.Lsyscall:
    mrs x24, nzcv
    mov x25, x1
    mov x19, x2
    mov x20, x3
    mov x21, x4
    mov x22, x5
    mov x23, x8
    mov x8, x0
    mov x0, x7
    mov x1, x6
    mov x3, x10
    mov x4, x23
    mov x5, x9

.macro route old, new
    cmp x8, #\old
    b.ne 1f
    mov x8, #\new
    b .Linvoke
1:
.endm
    route 0, 63     // read
    route 1, 64     // write
    route 3, 57     // close
    route 9, 222    // mmap
    route 11, 215   // munmap
    route 17, 67    // pread64
    route 18, 68    // pwrite64
    route 19, 65    // readv
    route 20, 66    // writev
    route 28, 233   // madvise
    route 13, 134   // rt_sigaction
    route 14, 135   // rt_sigprocmask
    route 24, 124   // sched_yield
    route 25, 216   // mremap
    route 39, 172   // getpid
    route 60, 93    // exit
    route 79, 17    // getcwd
    route 97, 163   // getrlimit
    route 99, 179   // sysinfo
    route 186, 178  // gettid
    route 202, 98   // futex
    route 228, 113  // clock_gettime
    route 231, 94   // exit_group
    route 263, 35   // unlinkat
    route 316, 276  // renameat2
    route 328, 287  // pwritev2
    route 332, 291  // statx
    cmp x8, #257
    b.eq .Lopen
    cmp x8, #5
    b.eq .Lfstat
    cmp x8, #262
    b.eq .Lfstatat
    cmp x8, #56
    b.eq .Lclone
    mov x0, #-38    // ENOSYS, never issue an untranslated call
    b .Lreturn

.Lopen:
    // The LP64 kernel supplies O_LARGEFILE itself.
    bic x2, x19, #0x3c000
    ubfx x16, x19, #16, #2
    bfi x2, x16, #14, #2
    ubfx x16, x19, #14, #1
    bfi x2, x16, #16, #1
    mov x8, #56
.Linvoke:
    svc #0
.Lreturn:
    msr nzcv, x24
    mov x1, x25
    mov x2, x19
    mov x3, x20
    mov x4, x21
    mov x5, x22
    mov x8, x23
    ret

.Lclone:
    // AArch64 takes TLS before child_tid. Only the child changes stack.
    mov x4, x10
    mov x3, x23
    mov x8, #220
    svc #0
    cbnz x0, .Lreturn
    mov x21, x6
    b .Lreturn

.Lfstat:
    mov x16, x1
    mov x8, #80
    b .Lstat
.Lfstatat:
    mov x16, x2
    mov x8, #79
.Lstat:
    svc #0
    cbnz x0, .Lreturn
    // Rearrange successful results into Rattle's 144-byte Linux struct.
    ldp w1, w3, [x16, #16]
    ldp w4, w5, [x16, #24]
    ldr x17, [x16, #32]
    str x3, [x16, #16]
    stp w1, w4, [x16, #24]
    stp w5, wzr, [x16, #32]
    str x17, [x16, #40]
    ldrsw x17, [x16, #56]
    str x17, [x16, #56]
    stp xzr, xzr, [x16, #120]
    str xzr, [x16, #136]
    b .Lreturn
.Lstart:
