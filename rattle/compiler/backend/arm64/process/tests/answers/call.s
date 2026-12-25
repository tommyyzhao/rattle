// SPDX-License-Identifier: Apache-2.0
// long call_raw(void *function, long a0, long a1, long a2): the whole of X0 that the function leaves.
    .text
    .globl _call_raw
    .p2align 2
_call_raw:
    stp x29, x30, [sp, #-16]!
    mov x29, sp
    mov x16, x0
    mov x0, x1
    mov x1, x2
    mov x2, x3
    blr x16
    ldp x29, x30, [sp], #16
    ret
