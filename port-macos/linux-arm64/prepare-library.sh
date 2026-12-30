#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# One-time cost for independent application optimization. All seven
# objects must record the versions of the full MIR used for inlining.
set -euo pipefail
if [[ $# != 1 ]]; then echo "usage: $0 NATIVE_OPTIMIZER_KIT" >&2; exit 2; fi
cd "$1"
ulimit -s 65536
if [[ -e optimized ]]; then echo "error: optimized already exists" >&2; exit 2; fi
tmp=$(mktemp -d .optimized.XXXXXXXX)
trap 'rm -rf "$tmp"' EXIT
libs=(core os access heap global alloc std)
inputs=(front mir/{core,os,access,heap,global,alloc,std}.rtb)
if [[ -f rattle-compiler.elf && ! front -ef rattle-compiler.elf ]]; then inputs+=(rattle-compiler.elf); fi
sha256sum "${inputs[@]}" > "$tmp/inputs"
deps=()
for name in "${libs[@]}"; do
    echo "optimizing $name" >&2
    ./front object -O3 --target aarch64-linux --library-crates core,os,access,heap,global,alloc,std \
        --crate-name "$name" --output "$tmp/$name.object" "mir/$name.rtb" "${deps[@]}"
    deps+=("mir/$name.rtb")
done
sha256sum --quiet -c "$tmp/inputs"
(cd "$tmp" && sha256sum ./{access,alloc,core,global,heap,os,std}.object > objects)
mv -T "$tmp" optimized
