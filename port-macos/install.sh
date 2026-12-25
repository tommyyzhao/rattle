#!/bin/bash
# Lays out a native toolchain: install.sh [FOLDER], by default dist. It needs build/rattle and build/self.
set -euo pipefail
cd "$(dirname "$0")"; to=${1:-dist}; mkdir -p "$to/bin" "$to/lib"
install build/rattle "$to/bin/rattle"
install rattle-arm64/target/release/rattle-arm64 "$to/bin/rattlec"
for c in core os access heap global alloc std; do cp build/self/$c.{interface,codegen-interface,bodies} "$to/lib/"; done
clang -O2 -mmacosx-version-min=14.4 -c rattle-arm64/src/runtime.c -o "$to/lib/runtime.o"
du -sh "$to"
