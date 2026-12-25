#!/bin/bash
# Inside the amd64 builder: write the MIR of hello and every first program to build/try/bodies.
mkdir -p build/try/bodies
S=build/stage3
one() { build/stage3/rattle bodies --library-crates core,os,access,heap,global,alloc,std --crate-name "$1" --output "build/try/bodies/$1.bodies" \
  --interface $S/core.interface --interface $S/std.interface --codegen-interface $S/core.codegen-interface --codegen-interface $S/std.codegen-interface "$2" || echo "FAILED $1"; }
one hello build/try/src/hello.rt
for d in tests/first_programs/*/; do one "$(basename "$d")" "$d/src/main.rt"; done
ls build/try/bodies | wc -l
