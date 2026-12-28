#!/bin/bash
# Builds the arm64 compiler, which writes macOS executables itself, as build/rattle-a64. build.sh has to have run first:
# its compiler, which goes through LLVM, compiles this one.
set -euo pipefail
cd "$(dirname "$0")"
# RATTLE and BACKEND name build.sh's compiler and its LLVM backend, if they were built in another checkout.
rattle=${RATTLE:-dist/bin/rattle}; export BACKEND=${BACKEND:-rattle-arm64/target/release/rattle-arm64}
for tool in "$rattle" "$BACKEND"; do [ -x "$tool" ] || { echo "no $tool: run build.sh, or set RATTLE and BACKEND" >&2; exit 1; }; done
python3 ../rattle/compiler/backend/arm64/layer.py --for-compiler > /dev/null
# Its std makes macOS's own calls, which runtime-macos.c passes on. Their list has to be the table's.
python3 rattle-arm64/macos-calls.py "$(command -v antt)" --check
# That compiler predates `aarch64-macos`. So it builds this one from roots that list only x86-64 Linux: a copy of the
# tree's links, with those roots copied. The compiler that it makes knows both targets, and builds from the tree itself.
stage0=build/arm64-stage0; rm -rf "$stage0"; cp -R -P build/arm64/rattle "$stage0"
# `find` doesn't go into the folders that are links, such as `tests`, so nothing outside the copy changes.
for root in $(find "$stage0" -name '*.rt' \( -type l -o -type f \) -exec grep -l '#!\[targets("x86_64-linux", "aarch64-macos")\]' {} +); do
  sed 's/#!\[targets("x86_64-linux", "aarch64-macos")\]/#![targets("x86_64-linux")]/' "$root" > "$root.new" && rm "$root" && mv "$root.new" "$root"
done
python3 self.py "$rattle" build/self-a64 "$stage0"
RATTLE_MACOS_CALLS=1 RUNTIME=runtime-macos.c LTO= ./compiler.sh build/self-a64 build/rattle-a64; rm -rf build/rattle-a64.modules
