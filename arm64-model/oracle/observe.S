// SPDX-License-Identifier: Apache-2.0
// observe(x, y, record, function, nzcv). Test functions use x0, x1, FP,
// LR and SP only. Keep the record and recovery SP in x19 and x20.
.text
.p2align 2
#ifdef __APPLE__
.globl _observe
_observe:
#else
.globl observe
observe:
#endif
    stp x29, x30, [sp, #-16]!
    mov x29, sp
    stp x19, x20, [sp, #-16]!
    stp x21, x22, [sp, #-16]!
    stp x23, x24, [sp, #-16]!
    stp x25, x26, [sp, #-16]!
    stp x27, x28, [sp, #-16]!
    mov x19, x2
    mov x20, sp
    // Each sentinel identifies the register in both halves. A 32-bit
    // restore must fail even when it gets the low word right.
    mov x21, #21
    movk x21, #21, lsl #48
    mov x7, #1
    movk x7, #1, lsl #48
    add x22, x21, x7
    add x23, x22, x7
    add x24, x23, x7
    add x25, x24, x7
    add x26, x25, x7
    add x27, x26, x7
    add x28, x27, x7
    adr x5, 1f
    stp x20, x29, [x19]
    str x5, [x19, #16]
    msr nzcv, x4
    blr x3
1:
    mrs x6, nzcv
    mov x5, sp
    stp x0, x1, [x19, #24]
    stp x5, x29, [x19, #40]
    stp x30, x6, [x19, #56]
    stp x21, x22, [x19, #72]
    stp x23, x24, [x19, #88]
    stp x25, x26, [x19, #104]
    stp x27, x28, [x19, #120]
    mov sp, x20
    ldp x27, x28, [sp], #16
    ldp x25, x26, [sp], #16
    ldp x23, x24, [sp], #16
    ldp x21, x22, [sp], #16
    ldp x19, x20, [sp], #16
    ldp x29, x30, [sp], #16
    ret
#ifndef __APPLE__
.section .note.GNU-stack,"",%progbits
#endif
