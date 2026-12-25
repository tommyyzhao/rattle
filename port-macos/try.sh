#!/bin/bash
# Inside the amd64 builder: build the standard library and a program from source, unproved, and run it.
# try.sh NAME ROOT
set -euo pipefail
mkdir -p build/try
L=library
build/stage3/rattle build --unproved --crate-name "$1" --output "build/try/$1" \
  --library-crates core,os,access,heap,global,alloc,std \
  core=$L/core/src/lib.rt os=$L/os/src/lib.rt,core access=$L/access/src/lib.rt,core,os \
  heap=$L/heap/src/lib.rt,core,access,os global=$L/global/src/lib.rt,core alloc=$L/alloc/src/lib.rt,core,global \
  std=$L/std/src/lib.rt,core,access,alloc,global,heap,os "$1=$2,core,std"
