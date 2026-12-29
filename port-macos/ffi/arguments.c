// SPDX-License-Identifier: Apache-2.0
#include <stdint.h>

typedef unsigned __int128 Wide;
typedef struct { Wide value; } Wrapped;
typedef struct { float a, b, c; } Triple;
typedef struct { float f; } Single;
typedef struct { uint8_t data[3]; } Three;
typedef struct { uint8_t data[17]; } Bytes;

// The first word occupies x0. Apple Clang starts the next pair at x1.
Wide odd(uint64_t first, Wide n, uint64_t last) {
    return n + first + last * 10;
}

Wide wrapped(uint64_t first, Wrapped n, uint64_t last) {
    return n.value + first + last * 10;
}

Wide last_pair(int a, int b, int c, int d, int e, Wide n, uint64_t tail) {
    return n + a + b + c + d + e + tail * 10;
}

// A non-float aggregate on the stack still occupies a whole word.
int whole_word(int a, int b, int c, int d, int e, int f, int g, int h,
               uint8_t left, Three three, uint8_t right) {
    return a + b + c + d + e + f + g + h + left + three.data[2] * 2 + right * 4;
}

// Only one float register remains. All three fields and the tail go on the stack.
float spill(float a, float b, float c, float d, float e, float f, float g, Triple t, float tail) {
    return a + b + c + d + e + f + g + t.a + t.b * 2 + t.c * 4 + tail * 8;
}

float packed(float a, float b, float c, float d, float e, float f, float g, float h,
             float head, Single middle, float tail) {
    return a + b + c + d + e + f + g + h + head + middle.f * 2 + tail * 4;
}

Bytes bytes17(uint8_t seed) {
    Bytes result;
    for (int i = 0; i < 17; ++i) result.data[i] = seed + i * 13;
    return result;
}
