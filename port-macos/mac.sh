#!/bin/bash
# Compiles a program's MIR to a native Mac executable: mac.sh FILE.bodies OUTPUT
set -euo pipefail
cd "$(dirname "$0")"
name=$(basename "$1" .bodies); M=seed/mir
rattle-arm64/target/release/rattle-arm64 ir "$name" "$2.ll" $M/{core,os,access,heap,global,alloc,std}.bodies "$1"
[ "${OPT:-}" ] || OPT=-O2
clang $OPT -Wno-override-module -o "$2" "$2.ll" rattle-arm64/src/runtime.c
