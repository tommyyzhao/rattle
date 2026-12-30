#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Run with the native compiler and its layered ARM64 sources.
set -euo pipefail
cd "$(dirname "$0")"
port=$(realpath ../../../../../port-macos)
emit="${TREE:-$port/build/arm64/rattle}/compiler/backend/codegen/optimizing/emit/src"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
# Start at the private Line interface without exporting it in the compiler.
mkdir "$work/emit" "$work/src"
cp "$emit"/*.rt "$work/emit/"
sed -E 's/^mod (encode|line|relocate);$/pub mod \1;/' "$emit/lib.rt" > "$work/emit/lib.rt"
deps=$(awk '$1=="o3_emit" {for(i=3;i<=NF;i++) printf ",%s",$i}' "$port/seed/crates.txt")
cp constants.rt "$work/src/main.rt"
python3 "$port/native.py" "$work/out" constants \
    --extra "o3_emit=$work/emit/lib.rt$deps" \
    --extra "constants=$work/src/main.rt,core,ids,image,machine,o3_emit,o3_graph,object,x64,x64_asm,x64_assemble,x64_encode,std"
"$work/out/constants" > "$work/words.s"
clang -O2 -Wall -Wextra -Werror constants.c "$work/words.s" -o "$work/run"
"$work/run"
if [[ -n ${ARM64_WORDS_DIR:-} ]]; then cp "$work/words.s" "$ARM64_WORDS_DIR/constants.s"; fi
