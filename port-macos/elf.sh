#!/bin/bash
# Has a native compiler build hello and the samples for x86-64 Linux, from the same sources and paths as samples-x86.sh.
P=$(cd "$(dirname "$0")"; pwd); R=$(realpath "$1"); cd $P/build/tree; ln -sfn $P/../rattle/tests tests; O=$P/build/elf; mkdir -p $O build/try/src 2>/dev/null; L=library
one() { "$R" build --unproved --crate-name "$1" --output "$O/$1" --library-crates core,os,access,heap,global,alloc,std \
  core=$L/core/src/lib.rt os=$L/os/src/lib.rt,core access=$L/access/src/lib.rt,core,os \
  heap=$L/heap/src/lib.rt,core,access,os global=$L/global/src/lib.rt,core alloc=$L/alloc/src/lib.rt,core,global \
  std=$L/std/src/lib.rt,core,access,alloc,global,heap,os "$1=$2,core,std" 2>&1 | sed '/no theorem covers/d'; }
for d in tests/first_programs/*/; do one "$(basename "$d")" "$d/src/main.rt"; done
