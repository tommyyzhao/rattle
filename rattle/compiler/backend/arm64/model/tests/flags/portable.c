// SPDX-License-Identifier: Apache-2.0
// Exact ARMv8-A words proved in Portable.antt. Also compare with RMIF
// itself on CPUs with FlagM (compile with -DCHECK_FLAGM there).
#include <stdint.h>
#include <stdio.h>

static unsigned replace(uint64_t initial, uint64_t source, int rotation) {
    uint64_t result;
#define SEQUENCE(words) __asm__ volatile( \
        "mov x22, %2\nmsr nzcv, %1\n" words "mrs %0, nzcv\n" \
        : "=r"(result) : "r"(initial), "r"(source) : "x16", "x22", "cc")
    if (rotation == 0) {
        SEQUENCE(".long 0xD53B4210, 0xB34106D0, 0xB3630210, 0xD51B4210\n");
    } else {
        SEQUENCE(".long 0xD53B4210, 0xB36302D0, 0xD51B4210\n");
    }
#ifdef CHECK_FLAGM
    uint64_t portable = result;
    if (rotation == 0) {
        SEQUENCE(".long 0xBA0006C2\n");
    } else {
        SEQUENCE(".long 0xBA1F86C2\n");
    }
    if (portable != result) return 16;
#endif
    return (unsigned)(result >> 28);
}

int main(void) {
    unsigned count = 0;
    const uint64_t high[] = {0, UINT64_MAX << 8, UINT64_C(1) << 63, UINT64_C(0x5555555555555500)};
    for (unsigned n = 0; n < 16; n++) {
        for (unsigned i = 0; i < 4; i++) {
            for (unsigned b = 0; b < 256; b++) {
                uint64_t value = high[i] | b;
                uint64_t flags = (uint64_t)n << 28;
                if (replace(flags, value, 0) != ((n & 13) | (b & 2)) ||
                    replace(flags, value, 63) != ((n & 13) | ((b & 1) << 1))) {
                    fprintf(stderr, "NZCV=%x, source=%llx\n", n, (unsigned long long)value);
                    return 1;
                }
                count += 2;
            }
        }
    }
    printf("%u carry replacements matched\n", count);
    return 0;
}
