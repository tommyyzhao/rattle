// SPDX-License-Identifier: Apache-2.0
// The Linux ARM64 counterpart of runtime/src/overflow.rt. Enter via B,
// without a return address or any usable space on the virtual stack.
// The compiler maps its integer registers to X0..X15 in number order.
.text
.macro check candidate
    // 1 <= limit - candidate <= 2^40, with unsigned word arithmetic.
    sub x16, x15, \candidate
    sub x16, x16, #1
    lsr x16, x16, #40
    cbz x16, .Lstack
.endm
    check x4
    check x0
    check x1
    check x2
    check x10
.Ltrap:
    brk #1
    udf #0
.Lstack:
    cbnz x14, .Lthread
    adr x1, .Lmain
    mov x2, #(.Lother - .Lmain)
    b .Lwrite
.Lthread:
    adr x1, .Lother
    mov x2, #(.Lend - .Lother)
.Lwrite:
    mov x0, #2
    mov x8, #64
    svc #0
    b .Ltrap
.Lmain:
    .ascii "thread 'main' has overflowed its stack\nfatal runtime error: stack overflow\n"
.Lother:
    .ascii "thread '<unknown>' has overflowed its stack\nfatal runtime error: stack overflow\n"
.Lend:
    .balign 4, 0
