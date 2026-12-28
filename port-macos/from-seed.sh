#!/bin/bash
# from-seed.sh SEED: builds this tree's compiler as build/native-o3/rattle and build/rattle-a64, with SEED, an older
# native compiler of this port. No LLVM. AnTT is built as a library beside it.
#
# An older seed doesn't know every target and language item that the sources name, so it compiles a copy without them.
# Its `object` step may have only the proved generator, whose code is slow. The compiler that it makes knows them, and
# builds itself twice from the sources as they are, to the same bytes.
set -euo pipefail
seed=$(realpath "$1"); cd "$(dirname "$0")"; here=$PWD
library=antt-link/target/release/libantt_link.dylib; shims=antt-link/src/native_shims.rs

# AnTT, as a library that macOS's loader finds beside the executable.
dylib() { (cd antt-link && cargo rustc --release --lib --crate-type cdylib --quiet -- \
  -C link-arg=-Wl,-install_name,@executable_path/libantt_link.dylib); }

# stage COMPILER TREE FOLDER [--proved]. The shims that AnTT's crate asks for are named as the compiler names them.
stage() {
  local crate options=()
  RATTLE=$1 TREE=$2 python3 native.py "$3" rattle -O3 ${4:-} --image "$library"
  for crate in $(grep "^antt " seed/crates.txt | cut -d' ' -f3-); do
    options+=(--interface "$here/$3/$crate.interface" --codegen-interface "$here/$3/$crate.codegen-interface"); done
  (cd "$2" && "$1" shims --library-crates core,os,access,heap,global,alloc,std --crate-name antt \
    --output "$here/$3/antt.shims" "${options[@]}" compiler/antt/src/lib.rt)
  if ! cmp -s "$3/antt.shims" $shims; then
    echo "The shims changed: AnTT is linked again. Commit $shims, or each new checkout does this too."
    # If that fails, the old shims come back, so that the next run doesn't take the old library for a new one.
    cp $shims build/old_shims.rs; cp "$3/antt.shims" $shims; dylib || { cp build/old_shims.rs $shims; exit 1; }
  fi
  cp "$library" "$3/"
}

python3 ../rattle/compiler/backend/arm64/layer.py --for-compiler > /dev/null
[ -e "$library" ] || dylib

old=build/seed-tree; rm -rf "$old"; cp -R -P build/arm64 "$old"
# `find` goes into no folder that is a link, so only the copy's own links are replaced.
find "$old/rattle"/{build,compiler,library} -name '*.rt' -type l -exec grep -lE '^#!\[targets\(.*"x86_64-windows"|#\[lang = "(win64_fn|unsafe_cell_new|unsafe_cell_raw_get)"\]' {} + | while read -r file; do
  sed -E -e '/^#!\[targets\(/s/, "x86_64-windows"//' -e '/#\[lang = "(win64_fn|unsafe_cell_new|unsafe_cell_raw_get)"\]/d' "$file" > "$file.new"
  mv -f "$file.new" "$file"
done

# A seed that takes `object --unproved` says so in its messages.
proved=--proved; ! grep -aq 'only `object` and a step' "$seed" || proved=
stage "$seed" "$here/$old/rattle" build/stage1 $proved
stage "$here/build/stage1/rattle" "$here/build/arm64/rattle" build/stage2
stage "$here/build/stage2/rattle" "$here/build/arm64/rattle" build/native-o3
cmp build/stage2/rattle build/native-o3/rattle; echo "The compiler reproduces itself"
# What these two were linked from is of no more use: another compiler would make it anew. Stage 1's stays, for the next run.
rm -f build/{stage2,native-o3}/*.{bodies,object,interface,codegen-interface}{,.key}
cp "$library" build/native-o3/rattle build/; mv build/rattle build/rattle-a64; echo "build/rattle-a64"
