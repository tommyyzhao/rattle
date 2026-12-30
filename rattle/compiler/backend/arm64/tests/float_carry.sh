#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# From a layered aarch64-macos tree, run the optimizer modules as a test program.
set -euo pipefail
cd "$(dirname "$0")"
port=$(realpath ../../../../../port-macos)
emit="${TREE:-$port/build/arm64/rattle}/compiler/backend/codegen/optimizing/emit/src"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/src"
cp "$emit"/{elements,flags,fuse,line}.rt "$work/src/"
cp float_carry.rt "$work/src/main.rt"
python3 "$port/native.py" "$work/out" float_carry \
    --extra "float_carry=$work/src/main.rt,core,ids,machine,object,x64,x64_asm,x64_encode,std"
"$work/out/float_carry" > "$work/words.s"
clang -O2 -Wall -Wextra -Werror float_carry.c "$work/words.s" -o "$work/run"
"$work/run"
if [[ -n ${ARM64_WORDS_DIR:-} ]]; then cp "$work/words.s" "$ARM64_WORDS_DIR/float_carry.s"; fi
