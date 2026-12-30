#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# The kit needs only front, the seven library objects, and core/std interfaces.
set -euo pipefail
release=false
if [[ ${1:-} == --release ]]; then release=true; shift; fi
if [[ $# != 2 ]]; then echo "usage: $0 [--release] FILE.rt OUTPUT" >&2; exit 2; fi
kit=$(cd "$(dirname "$0")" && pwd -P)
name=${1##*/}; name=${name%.*}; name=${name//[^a-zA-Z0-9_]/_}
tmp=$(mktemp -d "$(dirname "$2")/.rattle.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
ulimit -s 65536
common=(--target aarch64-linux --library-crates core,os,access,heap,global,alloc,std --crate-name "$name")
source_args=(--checks "$name" --lossy-casts "$name"
    --interface "$kit/core.rti" --codegen-interface "$kit/core.rtc"
    --interface "$kit/std.rti" --codegen-interface "$kit/std.rtc")
src=$(realpath -s -- "$1")
if "$release"; then
    if [[ ! -f $kit/mir/std.rtb ]]; then
        echo "error: --release requires a native optimizer kit with library bodies" >&2
        exit 2
    fi
    "$kit/front" bodies "${common[@]}" "${source_args[@]}" --output "$tmp/app.rtb" "$src"
    mir=("$tmp/app.rtb" "$kit"/mir/{core,os,access,heap,global,alloc,std}.rtb)
    if [[ -n ${RATTLE_OBJECT_CACHE:-} ]]; then
        python3 -I -S "$kit/object-cache.py" --native "$RATTLE_OBJECT_CACHE" "$kit" "$tmp" "$name" "${mir[@]}"
    else
        "$kit/front" object "${common[@]}" -O3 --whole-program --output "$tmp/app.object" "${mir[@]}"
    fi
    inputs=("$tmp/app.object")
else
    "$kit/front" object "${common[@]}" --baseline "${source_args[@]}" --output "$tmp/app.object" "$src"
    inputs=("$kit"/{core,os,access,heap,global,alloc,std}.object "$tmp/app.object")
fi
"$kit/front" link "${common[@]}" --unproved --output "$tmp/program" "${inputs[@]}"
mv -fT -- "$tmp/program" "$2"
