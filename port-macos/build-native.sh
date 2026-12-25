#!/bin/bash
# build-native.sh [--baseline] [FOLDER]: builds the compiler with its own arm64 generator, as FOLDER/rattle (by
# default build/native-o3, or build/native with --baseline), with AnTT beside it as libantt_link.dylib. No LLVM and no
# C is in the compiler then: its runtime calls libSystem itself, and it calls AnTT through adapters that it writes.
# build-arm64.sh has to have run first: its compiler builds this one.
#
# With --baseline each function's code is the generator's that is proved, which makes a compiler that is a few times
# slower. Without it, the code is optimized as -O3 builds are, by the generator that has no proof yet.
set -euo pipefail
cd "$(dirname "$0")"
level=-O3; [ "${1:-}" != --baseline ] || { level=; shift; }
out=${1:-build/native${level:+-o3}}
library=antt-link/target/release/libantt_link.dylib

# AnTT, as a library that macOS's loader finds beside the executable.
dylib() { (cd antt-link && cargo rustc --release --lib --crate-type cdylib --quiet -- \
  -C link-arg=-Wl,-install_name,@executable_path/libantt_link.dylib); }
dylib
python3 native.py "$out" rattle ${level:+"$level"} --image "$library"

# The shims that AnTT's crate asks for, named as this compiler names them. If they changed, AnTT is linked again.
options=(); for crate in $(grep "^antt " seed/crates.txt | cut -d' ' -f3-); do
  options+=(--interface "$PWD/$out/$crate.interface" --codegen-interface "$PWD/$out/$crate.codegen-interface"); done
(cd build/arm64/rattle && ../../rattle-a64 shims --library-crates core,os,access,heap,global,alloc,std \
  --crate-name antt --output "$OLDPWD/$out/antt.shims" "${options[@]}" compiler/antt/src/lib.rt)
if ! cmp -s "$out/antt.shims" antt-link/src/native_shims.rs; then
  cp "$out/antt.shims" antt-link/src/native_shims.rs
  dylib
fi
cp "$library" "$out/"
# It has to start, and load AnTT.
usage=$("$out/rattle" 2>&1 || true)
[[ $usage == "usage: rattle"* ]] || { echo "$out/rattle doesn't start" >&2; exit 1; }
echo "$out/rattle"
