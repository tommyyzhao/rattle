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
    "$kit/frontend" bodies --target x86_64-linux --crate-name "$name" \
        --library-crates core,os,access,heap,global,alloc,std --checks "$name" --lossy-casts "$name" \
        --interface "$lib/core.rti" --codegen-interface "$lib/core.rtc" \
        --interface "$lib/std.rti" --codegen-interface "$lib/std.rtc" \
        --output "$tmp/app.rtb" "$1"
)
"$kit/rattle-arm64" ir-linux "$name" "$tmp/app.ll" "$lib"/*.rtb "$tmp/app.rtb"
opt -passes="$passes" "$tmp/app.ll" -o "$tmp/app.bc"
llc -O2 -relocation-model=pic -filetype=obj "$tmp/app.bc" -o "$tmp/app.o"
cc -pie -pthread -Wl,-z,noexecstack,-z,max-page-size=16384 -s "$tmp/app.o" "$kit/runtime.o" -lm -o "$tmp/program"
mv -fT "$tmp/program" "$out"
