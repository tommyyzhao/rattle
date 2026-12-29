#!/bin/bash
# Builds the native toolchain into dist/, and checks that the compiler reproduces its own MIR.
set -euo pipefail
cd "$(dirname "$0")"; mkdir -p build
[ -d seed/mir ] || ./fetch-seed.sh
(cd rattle-arm64 && cargo build --release)
(cd antt-link && cargo build --locked --release --target-dir target)
LTO= ./compiler.sh seed/mir build/rattle
rm -rf build/self; python3 self.py build/rattle build/self
for f in seed/mir/*.bodies; do cmp "$f" "build/self/$(basename "$f")"; done
echo "The compiler reproduces its MIR"
./install.sh
