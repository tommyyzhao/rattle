#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
cd "$(dirname "$0")"
port=$(realpath ../../../../../port-macos)
tree=${TREE:-$port/build/arm64/rattle}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/src"
cp "$tree/compiler/backend/codegen/optimizing/x86/layout/src/verify.rt" "$work/src/"
cp local_branches.rt "$work/src/main.rt"
python3 "$port/native.py" "$work/out" local_branches \
    --extra "local_branches=$work/src/main.rt,core,ids,image,machine,refusal,x64,x64_asm,x64_assemble,x64_encode,x64_support,std"
"$work/out/local_branches"
