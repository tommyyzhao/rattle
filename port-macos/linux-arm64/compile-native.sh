#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# The kit needs only front, the seven library objects, and core/std interfaces.
set -euo pipefail
mode=baseline
entry=()
case ${1:-} in
    --release|--separate|--mixed|--strict) mode=$1; shift ;;
    --word-call)
        [[ $# == 5 && $2 =~ ^[a-z][a-z0-9_]*$ && $3 =~ ^[a-z][a-z0-9_]*$ ]] || { echo "expected --word-call CALLER HELPER FILE.rt OUTPUT" >&2; exit 2; }
        mode=--strict
        entry=(--word-entry "$2,$3")
        shift 3 ;;
    --word-entry)
        [[ $# == 4 && $2 =~ ^[a-z][a-z0-9_]*$ ]] || { echo "expected --word-entry NAME FILE.rt OUTPUT" >&2; exit 2; }
        mode=--strict
        entry=(--word-entry "$2")
        shift 2 ;;
esac
if [[ $# != 2 ]]; then echo "usage: $0 [--release|--separate|--mixed|--strict|--word-entry NAME|--word-call CALLER HELPER] FILE.rt OUTPUT" >&2; exit 2; fi
# Keep the common absolute-path invocation free of dirname/realpath forks.
here=${0%/*}
if [[ $here == "$0" ]]; then here=.; fi
kit=$(CDPATH= cd -- "${here:-/}" && pwd -P)
name=${1##*/}; name=${name%.*}; name=${name//[^a-zA-Z0-9_]/_}
parent=${2%/*}
if [[ $parent == "$2" ]]; then parent=.; fi
tmp=$(mktemp -d -- "$parent/.rattle.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
ulimit -s 65536
common=(--target aarch64-linux --library-crates core,os,access,heap,global,alloc,std --crate-name "$name")
source_args=(--checks "$name" --lossy-casts "$name"
    --interface "$kit/core.rti" --codegen-interface "$kit/core.rtc"
    --interface "$kit/std.rti" --codegen-interface "$kit/std.rtc")
case "$1" in
    *//*|*/./*|*/../*|*/.|*/..) src=$(realpath -s -- "$1") ;;
    /*) src=$1 ;;
    *) src=$(realpath -s -- "$1") ;;
esac
library=("$kit"/{core,os,access,heap,global,alloc,std}.object)
if [[ $mode == --mixed || $mode == --separate || $mode == --strict ]]; then
    if [[ ! -f $kit/optimized/inputs ]]; then
        echo "error: run prepare-library.sh on the optimizer kit first" >&2
        exit 2
    fi
    # Recompute the entire manifest so deleting a line cannot omit a check.
    (
        cd "$kit"
        inputs=(front mir/{core,os,access,heap,global,alloc,std}.rtb)
        if [[ -f rattle-compiler.elf && ! front -ef rattle-compiler.elf ]]; then inputs+=(rattle-compiler.elf); fi
        if ! sha256sum "${inputs[@]}" | cmp -s - optimized/inputs; then
            echo "error: optimized library does not match its compiler image or MIR" >&2
            exit 2
        fi
        cd optimized
        if ! LC_ALL=C sha256sum ./{access,alloc,core,global,heap,os,std}.object | cmp -s - objects; then
            echo "error: optimized library object mismatch" >&2
            exit 2
        fi
    )
    library=("$kit"/optimized/{core,os,access,heap,global,alloc,std}.object)
fi
if [[ $mode == --strict ]]; then
    libs=()
    for c in core os access heap global alloc std; do
        if [[ ! "$kit/$c.rts" -ef "$kit/optimized/$c.object" ]]; then
            echo "error: --strict requires the optimized CLI kit with matching .rts links" >&2
            exit 2
        fi
        libs+=("$c=$kit/$c.rti")
    done
    # Keep the caller's simple relative source name in diagnostics and
    # panic locations so strict builds can replay across checkout roots.
    if [[ $1 =~ ^[a-zA-Z_][a-zA-Z_0-9]*\.rt$ ]]; then src=$1; fi
    "$kit/rattle" build --unproved -O3 --no-fallback "${entry[@]}" "${common[@]}" --output "$tmp/program" \
        "${libs[@]}" "$name=$src,core,std"
    if (( ${#entry[@]} )) && [[ ! -f $tmp/program || -L $tmp/program || -x $tmp/program ]]; then
        echo "error: expected a non-executable word image" >&2
        exit 2
    fi
    mv -fT -- "$tmp/program" "$2"
    exit 0
fi
if [[ $mode == --release || $mode == --separate ]]; then
    if [[ ! -f $kit/mir/std.rtb ]]; then
        echo "error: $mode requires a native optimizer kit with library bodies" >&2
        exit 2
    fi
    "$kit/front" bodies "${common[@]}" "${source_args[@]}" --output "$tmp/app.rtb" "$src"
    mir=("$tmp/app.rtb" "$kit"/mir/{core,os,access,heap,global,alloc,std}.rtb)
    inputs=()
    scope=(--whole-program)
    if [[ $mode == --separate ]]; then
        inputs=("${library[@]}")
        scope=()
    fi
    if [[ -n ${RATTLE_OBJECT_CACHE:-} ]]; then
        python3 -I -S "$kit/object-cache.py" --native "$mode" "$RATTLE_OBJECT_CACHE" "$kit" "$tmp" "$name" "${mir[@]}"
    else
        "$kit/front" object "${common[@]}" -O3 "${scope[@]}" --output "$tmp/app.object" "${mir[@]}"
    fi
    inputs+=("$tmp/app.object")
else
    "$kit/front" object "${common[@]}" --baseline "${source_args[@]}" --output "$tmp/app.object" "$src"
    inputs=("${library[@]}" "$tmp/app.object")
fi
"$kit/front" link "${common[@]}" --unproved --output "$tmp/program" "${inputs[@]}"
mv -fT -- "$tmp/program" "$2"
