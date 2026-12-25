// SPDX-License-Identifier: Apache-2.0
//
// long measure(void *function, const long arguments[8], void *stack_top, long *changed)
//
// Calls the function with arguments 0 to 5 in X0 to X5 and 6 and 7 on the stack at SP, as Apple's convention has
// those after C's `...`, on a stack whose top is `stack_top`. X19 to X28 and D8 to D15 hold sentinels. `changed`
// gets a bit for each of them that the call didn't keep: bits 0 to 9 for X19 to X28, 10 to 17 for D8 to D15.
    .text
    .globl _measure
    .p2align 2
_measure:
    stp x29, x30, [sp, #-16]!
    mov x29, sp
    sub sp, sp, #160
    stp x19, x20, [sp, #0]
    stp x21, x22, [sp, #16]
    stp x23, x24, [sp, #32]
    stp x25, x26, [sp, #48]
    stp x27, x28, [sp, #64]
    stp d8, d9, [sp, #80]
    stp d10, d11, [sp, #96]
    stp d12, d13, [sp, #112]
    stp d14, d15, [sp, #128]
    str x3, [sp, #144]
    mov x16, x0
    mov x17, x1
    mov x9, sp
    mov sp, x2
    str x9, [sp, #-16]!
    ldp x10, x11, [x17, #48]
    stp x10, x11, [sp, #-16]!
    mov x19, #0x1919
    mov x20, #0x2020
    mov x21, #0x2121
    mov x22, #0x2222
    mov x23, #0x2323
    mov x24, #0x2424
    mov x25, #0x2525
    mov x26, #0x2626
    mov x27, #0x2727
    mov x28, #0x2828
    fmov d8, x19
    fmov d9, x20
    fmov d10, x21
    fmov d11, x22
    fmov d12, x23
    fmov d13, x24
    fmov d14, x25
    fmov d15, x26
    ldp x0, x1, [x17, #0]
    ldp x2, x3, [x17, #16]
    ldp x4, x5, [x17, #32]
    blr x16
    add sp, sp, #16
    mov x10, #0
    mov x11, #0x1919
    cmp x19, x11
    cset x12, ne
    orr x10, x10, x12
    mov x11, #0x2020
    cmp x20, x11
    cset x12, ne
    orr x10, x10, x12, lsl #1
    mov x11, #0x2121
    cmp x21, x11
    cset x12, ne
    orr x10, x10, x12, lsl #2
    mov x11, #0x2222
    cmp x22, x11
    cset x12, ne
    orr x10, x10, x12, lsl #3
    mov x11, #0x2323
    cmp x23, x11
    cset x12, ne
    orr x10, x10, x12, lsl #4
    mov x11, #0x2424
    cmp x24, x11
    cset x12, ne
    orr x10, x10, x12, lsl #5
    mov x11, #0x2525
    cmp x25, x11
    cset x12, ne
    orr x10, x10, x12, lsl #6
    mov x11, #0x2626
    cmp x26, x11
    cset x12, ne
    orr x10, x10, x12, lsl #7
    mov x11, #0x2727
    cmp x27, x11
    cset x12, ne
    orr x10, x10, x12, lsl #8
    mov x11, #0x2828
    cmp x28, x11
    cset x12, ne
    orr x10, x10, x12, lsl #9
    fmov x11, d8
    mov x13, #0x1919
    cmp x11, x13
    cset x12, ne
    orr x10, x10, x12, lsl #10
    fmov x11, d9
    mov x13, #0x2020
    cmp x11, x13
    cset x12, ne
    orr x10, x10, x12, lsl #11
    fmov x11, d10
    mov x13, #0x2121
    cmp x11, x13
    cset x12, ne
    orr x10, x10, x12, lsl #12
    fmov x11, d11
    mov x13, #0x2222
    cmp x11, x13
    cset x12, ne
    orr x10, x10, x12, lsl #13
    fmov x11, d12
    mov x13, #0x2323
    cmp x11, x13
    cset x12, ne
    orr x10, x10, x12, lsl #14
    fmov x11, d13
    mov x13, #0x2424
    cmp x11, x13
    cset x12, ne
    orr x10, x10, x12, lsl #15
    fmov x11, d14
    mov x13, #0x2525
    cmp x11, x13
    cset x12, ne
    orr x10, x10, x12, lsl #16
    fmov x11, d15
    mov x13, #0x2626
    cmp x11, x13
    cset x12, ne
    orr x10, x10, x12, lsl #17
    ldr x9, [sp], #16
    mov sp, x9
    ldr x3, [sp, #144]
    str x10, [x3]
    ldp x19, x20, [sp, #0]
    ldp x21, x22, [sp, #16]
    ldp x23, x24, [sp, #32]
    ldp x25, x26, [sp, #48]
    ldp x27, x28, [sp, #64]
    ldp d8, d9, [sp, #80]
    ldp d10, d11, [sp, #96]
    ldp d12, d13, [sp, #112]
    ldp d14, d15, [sp, #128]
    add sp, sp, #160
    ldp x29, x30, [sp], #16
    ret
