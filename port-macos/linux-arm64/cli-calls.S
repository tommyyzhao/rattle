// SPDX-License-Identifier: Apache-2.0
// The compiler uses Linux's path-only calls. AArch64 has their *at
// counterparts. Insert AT_FDCWD without touching the saved registers.
    cmp x8, #6
    b.ne 1f
    mov x16, x1
    mov x2, x1
    mov x1, x0
    mov x0, #-100
    mov x3, #256        // AT_SYMLINK_NOFOLLOW
    mov x8, #79         // newfstatat
    b .Lstat
1:
    cmp x8, #89
    b.ne 1f
    mov x3, x2
    mov x2, x1
    mov x1, x0
    mov x0, #-100
    mov x8, #78         // readlinkat
    b .Linvoke
1:
    cmp x8, #83
    b.ne 1f
    mov x2, x1
    mov x1, x0
    mov x0, #-100
    mov x8, #34         // mkdirat
    b .Linvoke
1:
