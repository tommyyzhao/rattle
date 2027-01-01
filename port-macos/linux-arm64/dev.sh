#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Short feedback loop on a trusted, installed native CLI kit.
set -euo pipefail
usage() { echo "usage: dev.sh check FILE.rt | dev.sh run FILE.rt [ARG...]" >&2; exit 2; }
(( $# >= 2 )) || usage
mode=$1
src=$2
shift 2
case $mode in
    check) (( $# == 0 )) || usage ;;
    run) ;;
    *) usage ;;
esac
name=${src##*/}
[[ $name =~ ^[a-zA-Z_][a-zA-Z_0-9]*\.rt$ && $src != *,* && $src != *=* ]] || usage
name=${name%.rt}
here=${0%/*}
[[ $here != "$0" ]] || here=.
kit=${here:-/}
if [[ $kit != /* ]]; then kit=$(cd -- "$kit" && pwd -P); fi
ulimit -s 65536
common=(--target aarch64-linux --library-crates core,os,access,heap,global,alloc,std --crate-name "$name")
# A private cache may reuse only silent successful checks. Compare the
# entire source, including trailing newlines. Reject NULs from the cache.
cache=${RATTLE_DEV_CACHE:-}
# Hosted front loads its sibling ELF. An upgrade can replace just that
# image while preserving the launcher. LLVM kits have no sibling image.
compiler=("$kit/front")
if [[ -f $kit/rattle-compiler.elf && ! $kit/front -ef $kit/rattle-compiler.elf ]]; then
    compiler+=("$kit/rattle-compiler.elf")
fi
# Only cache flat modules declared at the start of the root. Every other
# potential file dependency makes this invocation ineligible for reuse.
sources=("$src")
source_key() {
    local body rest module file dir
    local declaration=$'^mod ([A-Za-z_][A-Za-z_0-9]*);\n'
    dir=${src%/*}
    [[ $dir != "$src" ]] || dir=.
    if IFS= read -r -d '' body <"$src"; then return 1; fi
    rest=$body
    while [[ $rest =~ $declaration ]]; do
        module=${BASH_REMATCH[1]}
        rest=${rest#*;$'\n'}
        file=$dir/$module.rt
        [[ -f $file && ! -L $file && ! -e $dir/$module ]] || return 1
        if IFS= read -r -d '' body <"$file"; then return 1; fi
        [[ ! $body =~ mod|include|env!|path|macro ]] || return 1
        sources+=("$file")
    done
    [[ ! $rest =~ mod|include|env!|path|macro ]]
}
eligible=
if [[ -n $cache && -d $cache && -f $src && ! -L $src ]] && LC_ALL=C source_key; then
    eligible=yes
fi
if [[ $mode == check && -n $eligible && -x $kit/front ]]; then
    if [[ -x $kit/dev-check ]]; then
        exec "$kit/dev-check" "$cache" "$kit" "$name" "$0" "${sources[@]}"
    fi
    stamp=$(stat -Lc '%d:%i:%s:%z:%y' -- "${compiler[@]}" "$kit/core.rti" "$kit/std.rti" "$0" "${sources[@]}")
    key="$stamp:${#name}:$name:$(sha256sum -- "${sources[@]}")"
    if [[ -f $cache/check ]] && ! IFS= read -r -d '' saved <"$cache/check" && [[ $saved == "$key" ]]; then
        exit 0
    fi
    # Private output per invocation. A concurrent writer can only replace
    # the whole entry. No generated code is ever loaded from this cache.
    out=$cache/job.$BASHPID
    trap 'rm -f -- "$out.mir" "$out.log" "$out.key"' EXIT
    status=0
    "$kit/front" mir "${common[@]}" --interface "$kit/core.rti" --interface "$kit/std.rti" \
        --output "$out.mir" "$src" >"$out.log" 2>&1 || status=$?
    if [[ -s $out.log ]]; then
        cat "$out.log" >&2
    elif (( status == 0 )); then
        printf '%s' "$key" >"$out.key"
        mv -fT -- "$out.key" "$cache/check"
    fi
    exit "$status"
fi
# Serialize replacement, pin the selected inode before unlocking, and
# always execute the program again. Never cache stdout or a test result.
run_key() {
    stat -Lc '%d:%i:%s:%z:%y' -- "${compiler[@]}" "$kit"/{core,os,access,heap,global,alloc,std}.{rti,rtc,rto,rtb} "$0" "${sources[@]}" &&
        sha256sum -- "${sources[@]}"
}
run_cache=
if [[ $mode == run && -n $eligible && -d /proc/self/fd ]]; then
    exec 9>"$cache/lock"
    if flock -n 9; then
        if before=$(run_key); then
            if [[ -x $cache/app && -f $cache/run ]] &&
               [[ $(<"$cache/run") == "$before"$'\n'"$(sha256sum -- "$cache/app")" ]]; then
                exec 8<"$cache/app" 9>&-
                echo "note: reusing unproved developer build" >&2
                exec /proc/self/fd/8 "$@"
            fi
            run_cache=$cache
        fi
    fi
    if [[ -z $run_cache ]]; then exec 9>&-; fi
fi
tmp=$(mktemp -d -- "${TMPDIR:-/tmp}/rattle-dev.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
if [[ $mode == check ]]; then
    "$kit/front" mir "${common[@]}" --interface "$kit/core.rti" --interface "$kit/std.rti" \
        --output "$tmp/app.mir" "$src"
else
    libs=()
    for c in core os access heap global alloc std; do libs+=("$c=$kit/$c.rti"); done
    "$kit/front" build --unproved "${common[@]}" --output "$tmp/app" "${libs[@]}" "$name=$src,core,std"
    if [[ -n $run_cache ]]; then
        if [[ $(run_key) == "$before" ]]; then
            rm -f -- "$cache/run"
            cp -- "$tmp/app" "$cache/app.$BASHPID"
            mv -fT -- "$cache/app.$BASHPID" "$cache/app"
            printf '%s\n%s\n' "$before" "$(sha256sum -- "$cache/app")" >"$cache/run"
        fi
        exec 9>&-
    fi
    "$tmp/app" "$@"
fi
