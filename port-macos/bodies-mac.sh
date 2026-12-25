#!/bin/bash
# The same as bodies.sh, with the native compiler: bodies-mac.sh COMPILER FOLDER. Compares each file with x86's.
cd "$(dirname "$0")/../rattle"; P=../port-macos; R=$(cd $P; realpath "$1"); out=$(cd $P; mkdir -p "$2"; realpath "$2"); S=$P/dist/lib; same=0; differ=0
one() { "$R" bodies --library-crates core,os,access,heap,global,alloc,std --crate-name "$1" --output "$out/$1.bodies" \
  --interface $S/core.interface --interface $S/std.interface --codegen-interface $S/core.codegen-interface --codegen-interface $S/std.codegen-interface "$2" || echo "FAILED $1"
  if cmp "$out/$1.bodies" "$P/seed/samples/$1.bodies"; then same=$((same+1)); else differ=$((differ+1)); fi; }
# MIR holds its source's path, so this one needs the path that the x86 build gave it.
mkdir -p build/try/src; cp $P/seed/hello.rt build/try/src/; one hello build/try/src/hello.rt
for d in tests/first_programs/*/; do one "$(basename "$d")" "$d/src/main.rt"; done
echo "same $same, differ $differ"
