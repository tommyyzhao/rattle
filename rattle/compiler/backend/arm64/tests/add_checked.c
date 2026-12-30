#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
// Calls it by its own convention: arguments in X7 and X6 (rdi, rsi), stack in X4, limit in X15, result in X0.
static uint64_t call(uint64_t a, uint64_t b, uint64_t *moved) {
  static uint8_t stack[4096] __attribute__((aligned(16)));
  register uint64_t x7 __asm__("x7") = a; register uint64_t x6 __asm__("x6") = b;
  register uint64_t x4 __asm__("x4") = (uint64_t)(stack + 4096 - 8); register uint64_t x15 __asm__("x15") = (uint64_t)stack;
  register uint64_t x5 __asm__("x5") = 0x1234567; register uint64_t x0 __asm__("x0");
  __asm__ volatile("adr x16, 1f\nstr x16, [x4]\nb _add_checked\n1:\n"
    : "=r"(x0), "+r"(x7), "+r"(x6), "+r"(x4), "+r"(x15), "+r"(x5) : : "x1","x2","x3","x8","x9","x10","x11","x12","x13","x14","x16","x17","cc","memory");
  *moved = (x4 != (uint64_t)(stack + 4096)) | (x5 != 0x1234567) << 1; return x0;
}
int main(void) {
  long n = 0, bad = 0; uint64_t moved;
  for (int a = 0; a < 256; a++) for (int b = 0; a + b < 256; b++) { n++;
    uint64_t junk = (uint64_t)(a * 7919 + b) << 8; uint64_t r = call(a | junk, b | junk << 3, &moved);
    if (r != (uint64_t)(a + b) || moved) bad++; }
  printf("%ld calls, %ld wrong; 19 + 23 = %" PRIu64 "\n", n, bad, call(19, 23, &moved)); return bad != 0;
}
