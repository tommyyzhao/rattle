// SPDX-License-Identifier: Apache-2.0
// Darwin arm64. Return X0 and the NZCV snapshot in X1 as a two-word struct.
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

struct result { uint64_t value, flags; };
extern struct result add_full(uint64_t, uint64_t);
extern struct result sub_full(uint64_t, uint64_t);

__asm__(".text\n.p2align 2\n"
        "_add_full:\n"
        ".long 0xAB010000\n" // ADDS X0, X0, X1
        ".long 0xD500401F\n" // CFINV
        "mrs x1, nzcv\nret\n"
        "_sub_full:\n"
        ".long 0xEB010000\n" // SUBS X0, X0, X1
        "mrs x1, nzcv\nret\n");

static void check(uint64_t a, uint64_t b, int subtract) {
    struct result actual = subtract ? sub_full(a, b) : add_full(a, b);
    __int128 x = (int64_t)a, y = (int64_t)b;
    __int128 exact = subtract ? x - y : x + y;
    uint64_t value = (uint64_t)exact;
    int overflow = exact < INT64_MIN || exact > INT64_MAX;
    int cf = subtract ? a < b : a > UINT64_MAX - b;
    // The optimizer represents CF by the complement of architectural C.
    unsigned expected = (value >> 63) * 8 + (value == 0) * 4 + !cf * 2 + overflow;
    unsigned nzcv = (actual.flags >> 28) & 15;
    if (actual.value != value || nzcv != expected) {
        fprintf(stderr, "%" PRIx64 " %c %" PRIx64 ": got %" PRIx64 " NZCV=%x, expected %" PRIx64 " NZCV=%x\n",
                a, subtract ? '-' : '+', b, actual.value, nzcv, value, expected);
        exit(1);
    }
}

int main(void) {
    const uint64_t edges[] = {0, 1, 2, INT64_MAX - 1, INT64_MAX, UINT64_C(1) << 63,
                              (UINT64_C(1) << 63) + 1, UINT64_MAX - 1, UINT64_MAX};
    const size_t n = sizeof edges / sizeof edges[0];
    for (size_t i = 0; i < n; ++i)
        for (size_t j = 0; j < n; ++j)
            for (int sub = 0; sub <= 1; ++sub)
                check(edges[i], edges[j], sub);
    printf("%zu result and NZCV checks passed\n", 2 * n * n);
    return 0;
}
