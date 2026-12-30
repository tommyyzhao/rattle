// SPDX-License-Identifier: Apache-2.0
// Apple arm64 passes the integer operands in X0/X1 and the floats in V0/V1.
#include <inttypes.h>
#include <math.h>
#include <stdio.h>

typedef struct { uint64_t value, reader; } Pair;

#define DECLARE(type, name) \
    extern type name##_32(uint64_t, uint64_t, float, float); \
    extern type name##_64(uint64_t, uint64_t, double, double)
DECLARE(uint64_t, sbb);
DECLARE(uint64_t, sbb32);
DECLARE(uint64_t, adc0);
DECLARE(uint64_t, sbbneg);
DECLARE(uint64_t, sbbneg64);
DECLARE(uint64_t, below);
DECLARE(uint64_t, parity);
DECLARE(Pair, set_adc);
DECLARE(Pair, cmov_sbb);
DECLARE(Pair, inc_adc);
DECLARE(Pair, cmp_adc);
DECLARE(uint64_t, fallthrough);
DECLARE(uint64_t, taken);

static unsigned checks, errors;

static void check(const char *name, double a, double b, uint64_t got, uint64_t want) {
    ++checks;
    if (got != want && ++errors <= 4)
        fprintf(stderr, "%s(%g, %g) got %" PRIx64 ", expected %" PRIx64 "\n", name, a, b, got, want);
}

// All test operands are exactly representable in either precision.
#define CHECK(name, want) do { \
    check(#name "_32", a, b, name##_32(x, y, a, b), (want)); \
    check(#name "_64", a, b, name##_64(x, y, a, b), (want)); \
} while (0)

#define CHECK_PAIR(name, value_want, reader_want) do { \
    Pair s = name##_32(x, y, a, b), d = name##_64(x, y, a, b); \
    check(#name "_32.value", a, b, s.value, (value_want)); \
    check(#name "_64.value", a, b, d.value, (value_want)); \
    check(#name "_32.reader", a, b, s.reader, (reader_want)); \
    check(#name "_64.reader", a, b, d.reader, (reader_want)); \
} while (0)

extern uint64_t selected_signs(uint64_t);
int main(void) {
    for (unsigned byte = 0; byte < 256; ++byte)
        check("selected_signs", byte, 0, selected_signs(byte), byte < 128 ? 0 : 65535);
    const double values[] = {NAN, -INFINITY, -1, -0.0, 0.0, 1, INFINITY};
    const uint64_t integers[] = {0, 1, UINT32_MAX, UINT64_MAX};
    for (size_t i = 0; i < sizeof values / sizeof *values; ++i)
        for (size_t j = 0; j < sizeof values / sizeof *values; ++j)
            for (size_t k = 0; k < sizeof integers / sizeof *integers; ++k) {
                double a = values[i], b = values[j];
                uint64_t x = integers[k], y = k;
                uint64_t pf = isnan(a) || isnan(b);
                uint64_t cf = pf || a < b;
                CHECK(sbb, x - y - cf);
                CHECK(sbb32, (uint32_t)(x - y - cf));
                CHECK(adc0, x + cf);
                CHECK(sbbneg, (uint32_t)(x + 1 - cf));
                CHECK(sbbneg64, x + 1 - cf);
                CHECK(below, (x & ~UINT64_C(255)) | cf);
                CHECK(parity, (x & ~UINT64_C(255)) | pf);

                y |= UINT64_C(0x123456789abcde00);
                uint64_t parity = (y & ~UINT64_C(255)) | pf;
                uint64_t selected = cf ? x : y;
                CHECK_PAIR(set_adc, x + cf, parity);
                CHECK_PAIR(cmov_sbb, x - selected - cf, selected);
                CHECK_PAIR(inc_adc, x + 1 + cf, parity);
                CHECK_PAIR(cmp_adc, x + (x < 1), parity);
                CHECK(fallthrough, a > b ? x : x - y - cf);
                CHECK(taken, cf ? x - y - cf : x);
            }
    printf("%u native comparison checks, %u failures\n", checks, errors);
    return errors != 0;
}
