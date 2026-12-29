// SPDX-License-Identifier: Apache-2.0
// Read back the linked instructions, including the displacement of BL.
// Only statically assembled functions in the generated table can run.
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint64_t (*function)(uint64_t, uint64_t);
extern void observe(uint64_t, uint64_t, uint64_t *, function, uint64_t);
struct program {
    const char *ops;
    function start;
    const unsigned char *end;
};
#include "programs.h"

// The observer keeps its record and recovery SP in caller-saved X9/X10.
// Before calling anything, check the linked image against the small set
// of templates that cannot write them or call out to another function.
// Lean separately checks the exact instruction sequence for each program.
static int observer_compatible(uintptr_t pc, uintptr_t end) {
    // Save FP/LR, set FP, BL to the next template, add, restore FP/LR, RET.
    static const uint32_t call[] = {
        0xa9bf7bfd, 0x910003fd, 0x94000004, 0x8b010000, 0xa8c17bfd, 0xd65f03c0
    };
    while (end - pc >= 4) {
        uint32_t word;
        memcpy(&word, (const void *)pc, sizeof word);
        switch (word) {
        case 0x8b010000: case 0xcb010000: case 0xca010000: // add, sub, xor
        case 0xca003400: case 0x8b000800: case 0xcb011c00: // fold, scale, mix
            pc += 4;
            break;
        case 0xa9bf7bfd:
            if (end - pc < sizeof call || memcmp((const void *)pc, call, sizeof call)) return 0;
            pc += sizeof call;
            break;
        case 0xd65f03c0: // final RET
            return end - pc == 4;
        default:
            return 0;
        }
    }
    return 0;
}

int main(void) {
    size_t index, count;
    int fields;
    while ((fields = scanf("%zu%zu", &index, &count)) == 2) {
        if (index >= sizeof(programs) / sizeof(*programs) || count == 0) return 2;
        const struct program p = programs[index];
        uintptr_t pc = (uintptr_t)p.start;
        uintptr_t end = (uintptr_t)p.end;
        if (pc >= end || end - pc > 4096 || ((pc | end) & 3)) return 2;
        if (!observer_compatible(pc, end)) {
            fputs("unsupported observer instruction sequence\n", stderr);
            return 2;
        }
        printf("%s %zu %" PRIuPTR, p.ops, count, pc);
        for (uintptr_t addr = pc; addr < end; addr += 4) {
            uint32_t insn;
            memcpy(&insn, (const void *)addr, sizeof insn);
            printf(" %" PRIu32, insn);
        }
        putchar('\n');
        for (size_t i = 0; i < count; ++i) {
            // Three entry words, six return values, then X19 through X28.
            uint64_t x, y, flags, record[19] = {0};
            if (scanf("%" SCNu64 "%" SCNu64 "%" SCNu64, &x, &y, &flags) != 3 || flags > 15)
                return 2;
            observe(x, y, record, p.start, flags << 28);
            printf("%" PRIu64 " %" PRIu64 " %" PRIu64, x, y, flags);
            for (size_t j = 0; j < sizeof record / sizeof *record; ++j) printf(" %" PRIu64, record[j]);
            putchar('\n');
        }
    }
    if (fields != EOF || !feof(stdin) || ferror(stdin)) return 2;
    return fflush(stdout) == 0 && !ferror(stdout) ? 0 : 2;
}
