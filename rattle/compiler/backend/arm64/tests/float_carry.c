// SPDX-License-Identifier: Apache-2.0
// Apple arm64 passes the integer operands in X0/X1 and the floats in V0/V1.
#include <inttypes.h>
#include <math.h>
#include <stdio.h>

#define DECLARE(name) \
    extern uint64_t name##_32(uint64_t, uint64_t, float, float); \
    extern uint64_t name##_64(uint64_t, uint64_t, double, double)
DECLARE(sbb);
DECLARE(sbb32);
DECLARE(adc0);
DECLARE(sbbneg);
DECLARE(sbbneg64);
DECLARE(below);
DECLARE(parity);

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

int main(void) {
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
            }
    printf("%u native comparison checks, %u failures\n", checks, errors);
    return errors != 0;
}
