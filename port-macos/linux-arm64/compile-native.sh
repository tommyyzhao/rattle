#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# The kit needs only front, the seven library objects, and core/std interfaces.
set -euo pipefail
if [[ $# != 2 ]]; then echo "usage: $0 FILE.rt OUTPUT" >&2; exit 2; fi
kit=$(cd "$(dirname "$0")" && pwd -P)
name=${1##*/}; name=${name%.*}; name=${name//[^a-zA-Z0-9_]/_}
tmp=$(mktemp -d "$(dirname "$2")/.rattle.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
ulimit -s 65536
common=(--target aarch64-linux --library-crates core,os,access,heap,global,alloc,std --crate-name "$name")
"$kit/front" object "${common[@]}" --baseline --checks "$name" --lossy-casts "$name" \
    --interface "$kit/core.rti" --codegen-interface "$kit/core.rtc" \
    --interface "$kit/std.rti" --codegen-interface "$kit/std.rtc" --output "$tmp/app.object" "$(realpath -s -- "$1")"
"$kit/front" link "${common[@]}" --unproved --output "$tmp/program" \
    "$kit"/{core,os,access,heap,global,alloc,std}.object "$tmp/app.object"
mv -fT "$tmp/program" "$2"
