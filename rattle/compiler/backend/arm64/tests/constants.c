// SPDX-License-Identifier: Apache-2.0
#include <assert.h>
#include <stdint.h>
#include <stdio.h>

extern uint64_t low(void), high(void), wide(void);

#define CHECK(name, first, last) do { \
    extern int64_t name(void), name##_tail(void); \
    assert(name() == (first)); \
    assert(name##_tail() == (last)); \
} while (0)

int main(void) {
    assert(low() == 0xffff1234ULL);
    assert(high() == 0x1234ffffULL);
    assert(wide() == 0x1ffffffffULL);
    // The first constant is aligned to 16 bytes. Its base is 16 bytes earlier.
    CHECK(small, -4, -8);
    CHECK(far, 1048576, -8);
    CHECK(offset, 1048588, -8);
    CHECK(aligned, 1048560, -12);
    CHECK(last, 1048572, 0);
    CHECK(branch, 1048584, -12);
    CHECK(cascade, 1048552, -12);
    puts("ARM64 MOVN and pool addresses passed");
}
