#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Run the bundle from pack-words.sh on Linux AArch64 with only a C toolchain.
set -euo pipefail
cd "$(dirname "$0")"
if [[ $(uname -sm) != 'Linux aarch64' ]]; then
    echo 'requires Linux aarch64' >&2
    exit 1
fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
# The two fixtures below use FlagM, absent on older ARMv8 cores. These
# substitutions are specific to their checked instruction sequences.
# X16 is dead across both sites. No PC-relative reference spans either.
# Keep the original words on machines advertising FlagM.
if ! grep -qw flagm /proc/cpuinfo; then
    echo 'ARMv8 compatibility variants for add_checked and float_carry (no FlagM)'
    test "$(grep -Fxc '.long 0xd500401f' add_checked.s)" = 1
    test "$(grep -Fxc '.long 3122628290' float_carry.s)" = 2
    # CFINV toggles NZCV bit 29. RMIF X22,#63,#2 replaces it with X22 bit 0.
    sed 's/^\.long 0xd500401f$/mrs x16, nzcv; eor x16, x16, #0x20000000; msr nzcv, x16/' add_checked.s > "$work/add_checked.s"
    sed 's/^\.long 3122628290$/mrs x16, nzcv; bfi x16, x22, #29, #1; msr nzcv, x16/' float_carry.s > "$work/float_carry.s"
fi
for name in constants add_checked float_carry; do
    source=$name.s
    if [[ -f $work/$source ]]; then source=$work/$source; fi
    "${CC:-cc}" -O2 -Wall -Wextra -Werror -Wl,-z,noexecstack "$name.c" "$source" -o "$work/$name"
    "$work/$name"
done
