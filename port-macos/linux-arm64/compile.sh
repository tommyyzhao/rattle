#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Build a single application from source with the Linux bootstrap kit.
set -euo pipefail
passes=sroa,early-cse,simplifycfg
if [[ ${1:-} == --release ]]; then
    passes='default<O2>'
    shift
fi
if [[ $# != 2 ]]; then echo "usage: $0 [--release] FILE.rt OUTPUT" >&2; exit 2; fi
kit=$(cd "$(dirname "$0")" && pwd -P)
lib=$kit/lib
out=$2
name=${1##*/}; name=${name%.*}; name=${name//[^a-zA-Z0-9_]/_}
tmp=$(mktemp -d "$(dirname "$out")/.rattle.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
# The frontend recurses on the main thread.
(
    ulimit -s 65536
    "$kit/frontend" bodies --target aarch64-linux --crate-name "$name" \
        --library-crates core,os,access,heap,global,alloc,std --checks "$name" --lossy-casts "$name" \
        --interface "$lib/core.rti" --codegen-interface "$lib/core.rtc" \
        --interface "$lib/std.rti" --codegen-interface "$lib/std.rtc" \
        --output "$tmp/app.rtb" "$1"
)
if [[ -n ${RATTLE_OBJECT_CACHE:-} ]]; then
    python3 -I -S "$kit/object-cache.py" "$RATTLE_OBJECT_CACHE" "$kit" "$tmp" "$name" "$passes" \
        "$lib"/*.rtb "$tmp/app.rtb"
else
    bash "$kit/backend.sh" "$kit" "$tmp" "$name" "$passes" "$lib"/*.rtb "$tmp/app.rtb"
fi
cc -pie -pthread -Wl,-z,noexecstack,-z,max-page-size=16384 -s "$tmp/app.o" "$kit/runtime.o" -lm -o "$tmp/program"
mv -fT "$tmp/program" "$out"
