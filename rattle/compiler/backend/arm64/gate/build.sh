#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# build.sh OUTPUT: builds the gate, which runs the ELF file that the proved linker writes: OUTPUT PROGRAM [ARGUMENT]...
# build.sh --launcher OUTPUT: builds what the compiler puts beside the program in each executable, as hexadecimal text.
set -euo pipefail
kind=gate; [ "$1" != --launcher ] || { kind=launcher; shift; }
out=$(realpath "$(dirname "$1")")/$(basename "$1"); cd "$(dirname "$0")"; t=$(mktemp -d); trap 'rm -r "$t"' EXIT
python3 make_calls.py > "$t/calls.inc"
if [ $kind = gate ]; then
  clang -O1 -g -I"$t" -Wno-return-type -o "$out" gate.c
else
  clang -Os -DLAUNCHER -I"$t" -Wno-return-type -mmacosx-version-min=14.4 -Wl,-dead_strip -Wl,-x -Wl,-headerpad,0x1000 -o "$t/launcher" gate.c
  strip -S -x "$t/launcher" 2> /dev/null
  xxd -p -c 64 "$t/launcher" > "$out"
fi
