#!/bin/bash
# Builds the arm64 compiler, which writes macOS executables itself, as build/rattle-a64. build.sh has to have run first:
# its compiler, which goes through LLVM, compiles this one.
set -euo pipefail
cd "$(dirname "$0")"
# RATTLE and BACKEND name build.sh's compiler and its LLVM backend, if they were built in another checkout.
rattle=${RATTLE:-dist/bin/rattle}; export BACKEND=${BACKEND:-rattle-arm64/target/release/rattle-arm64}
for tool in "$rattle" "$BACKEND"; do [ -x "$tool" ] || { echo "no $tool: run build.sh, or set RATTLE and BACKEND" >&2; exit 1; }; done
tree=$(TARGET=aarch64-macos python3 ../rattle/compiler/backend/arm64/layer.py --for-compiler)
# Its std makes macOS's own calls, which runtime-macos.c passes on. Their list has to be the table's.
python3 rattle-arm64/macos-calls.py "$(command -v antt)" --check
# build.sh already checks the same crate target declarations in the shared tree.
python3 self.py "$rattle" build/self-a64 "$tree"
RATTLE_MACOS_CALLS=1 RUNTIME=runtime-macos.c LTO= ./compiler.sh build/self-a64 build/rattle-a64; rm -rf build/rattle-a64.modules
