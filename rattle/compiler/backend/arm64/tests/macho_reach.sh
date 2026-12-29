#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
cd "$(dirname "$0")"
port=$(realpath ../../../../../port-macos)
tree=${TREE:-$port/build/arm64/rattle}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/src"
cp "$tree/compiler/cli/src/mac.rt" "$work/src/"
cp macho_reach.rt "$work/src/main.rt"
python3 "$port/native.py" "$work/out" macho_reach \
    --extra "macho_reach=$work/src/main.rt,core,arm64_macho,object,runtime,std"
"$work/out/macho_reach"
