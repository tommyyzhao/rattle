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
    # The exact MRS, EOR/BFI and MSR words are checked in model/tests/flags.
    # CFINV toggles NZCV bit 29. RMIF X22,#63,#2 replaces it with X22 bit 0.
    sed 's/^\.long 0xd500401f$/.long 0xD53B4210, 0xD2630210, 0xD51B4210/' add_checked.s > "$work/add_checked.s"
    sed 's/^\.long 3122628290$/.long 0xD53B4210, 0xB36302D0, 0xD51B4210/' float_carry.s > "$work/float_carry.s"
fi
for name in constants add_checked float_carry; do
    source=$name.s
    if [[ -f $work/$source ]]; then source=$work/$source; fi
    "${CC:-cc}" -O2 -Wall -Wextra -Werror -Wl,-z,noexecstack "$name.c" "$source" -o "$work/$name"
    "$work/$name"
done
