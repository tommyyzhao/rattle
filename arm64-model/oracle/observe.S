// SPDX-License-Identifier: Apache-2.0
// observe(x, y, record, function, nzcv). Test functions use x0, x1, FP,
// LR and SP only. The private generated functions leave x9 and x10
// untouched. This is not an observer for arbitrary ABI callees.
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
    mov x9, x2
    mov x10, sp
    // Each sentinel identifies the register in both halves. A 32-bit
    // restore must fail even when it gets the low word right.
    mov x19, #19
    movk x19, #19, lsl #48
    mov x7, #1
    movk x7, #1, lsl #48
    add x20, x19, x7
    add x21, x20, x7
    add x22, x21, x7
    add x23, x22, x7
    add x24, x23, x7
    add x25, x24, x7
    add x26, x25, x7
    add x27, x26, x7
    add x28, x27, x7
    adr x5, 1f
    stp x10, x29, [x9]
    str x5, [x9, #16]
    msr nzcv, x4
    blr x3
1:
    mrs x6, nzcv
    mov x5, sp
    stp x0, x1, [x9, #24]
    stp x5, x29, [x9, #40]
    stp x30, x6, [x9, #56]
    stp x19, x20, [x9, #72]
    stp x21, x22, [x9, #88]
    stp x23, x24, [x9, #104]
    stp x25, x26, [x9, #120]
    stp x27, x28, [x9, #136]
    mov sp, x10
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
