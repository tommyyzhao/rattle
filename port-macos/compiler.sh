#!/bin/bash
# Builds a native compiler from its MIR: compiler.sh FOLDER_OF_BODIES OUTPUT. The modules go beside OUTPUT.
# RUNTIME names the runtime in rattle-arm64/src to link, which has to match the calls that BACKEND was told of.
set -euo pipefail
cd "$(dirname "$0")"
w="$2.modules"; rm -rf "$w"; mkdir -p "$w"
${BACKEND:-rattle-arm64/target/release/rattle-arm64} ir rattle "$w" "$1"/*.bodies
F="-Wno-override-module -mmacosx-version-min=14.4 -O2"
ls "$w"/*.ll | xargs -P "$(sysctl -n hw.ncpu)" -I{} clang $F ${LTO--flto=thin} -c {} -o {}.o
clang $F -c "rattle-arm64/src/${RUNTIME:-runtime.c}" -o "$w/runtime.o"
clang $F ${LTO--flto=thin} -Wl,-dead_strip -o "$2" "$w"/*.o antt-link/target/release/libantt_link.a
