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
# Length-prefix path and contents for an unambiguous binary comparison.
# source_key runs in the C locale, so lengths count bytes including final LFs.
source_bytes=
source_sizes=()
remember_source() {
    if [[ $mode == check && ! -x $kit/dev-check ]]; then
        source_bytes+="${#1}:$1${#2}:$2"
        source_sizes+=("${#2}")
    fi
}
source_key() {
    local body rest module file dir
    local declaration=$'^mod ([A-Za-z_][A-Za-z_0-9]*);\n'
    dir=${src%/*}
    [[ $dir != "$src" ]] || dir=.
    if IFS= read -r -d '' body <"$src"; then return 1; fi
    remember_source "$src" "$body"
    rest=$body
    while [[ $rest =~ $declaration ]]; do
        module=${BASH_REMATCH[1]}
        rest=${rest#*;$'\n'}
        file=$dir/$module.rt
        [[ -f $file && ! -L $file && ! -e $dir/$module ]] || return 1
        if IFS= read -r -d '' body <"$file"; then return 1; fi
        [[ ! $body =~ mod|include|env!|path|macro ]] || return 1
        remember_source "$file" "$body"
        sources+=("$file")
    done
    [[ ! $rest =~ mod|include|env!|path|macro ]]
}
eligible=
native_sources=
if [[ -n $cache && -d $cache && -f $src && ! -L $src ]]; then
    if [[ $mode == run && $src == main.rt && -x $kit/dev-check ]]; then
        # Let run_key establish eligibility while reading the exact bytes.
        native_sources=yes
        eligible=yes
    elif LC_ALL=C source_key; then
        eligible=yes
    fi
fi
if [[ $mode == check && -n $eligible && -x $kit/front ]]; then
    if [[ -x $kit/dev-check ]]; then
        exec "$kit/dev-check" "$cache" "$kit" "$name" "$0" "${sources[@]}"
    fi
    # A newer source rules out reuse. Overlap metadata collection with
    # compilation on definite misses. Inputs must be stable for the call.
    possible=yes
    for file in "${sources[@]}"; do
        if [[ $file -nt $cache/check ]]; then possible=; break; fi
    done
    exec 7< <(stat -Lc '%s:%d:%i:%z:%y' -- "${sources[@]}" "${compiler[@]}" "$kit/core.rti" "$kit/std.rti" "$0")
    metadata=$!
    make_key() {
        local stamp remaining size
        IFS= read -r -d '' stamp <&7 || :
        exec 7<&-
        wait "$metadata" || return 1
        # Bash read reports both EOF and I/O errors as failure. Reject
        # partial reads even when timestamps match.
        remaining=$stamp
        for size in "${source_sizes[@]}"; do
            [[ ${remaining%%:*} == "$size" ]] || return 1
            remaining=${remaining#*$'\n'}
        done
        key="shell-check-v2:$stamp:${#name}:$name:$source_bytes"
    }
    key=
    if [[ $possible ]] && make_key && [[ -f $cache/check ]] &&
       ! IFS= read -r -d '' saved <"$cache/check" && [[ $saved == "$key" ]]; then
        exit 0
    fi
    # Never publish MIR. Reuse the private diagnostics file for a successful
    # cache entry and replace it atomically without a second cleanup process.
    out=$cache/job.$BASHPID.log
    trap 'rm -f -- "$out"' EXIT
    status=0
    "$kit/front" mir "${common[@]}" --interface "$kit/core.rti" --interface "$kit/std.rti" \
        --output /dev/null "$src" 7<&- >"$out" 2>&1 || status=$?
    if [[ ! $possible ]]; then make_key || key=; fi
    if [[ -s $out ]]; then
        if IFS= read -r -d '' diagnostic <"$out"; then
            cat "$out" >&2
        else
            printf '%s' "$diagnostic" >&2
        fi
    elif (( status == 0 )) && [[ $key ]]; then
        printf '%s' "$key" >"$out"
        exec mv -fT -- "$out" "$cache/check"
    fi
    exit "$status"
fi
# Serialize replacement, pin the selected inode before unlocking, and
# always execute the program again. Never cache stdout or a test result.
run_key() {
    # A repaired source may have a new inode. Keep kit identity strict.
    pwd -P &&
        stat -Lc '%d:%i:%s:%z:%y' -- "${compiler[@]}" "$kit"/{core,os,access,heap,global,alloc,std}.{rti,rtc,rto,rtb} "$0" &&
        if [[ $native_sources ]]; then
            "$kit/dev-check" --run-sources | sha256sum
        else
            sha256sum -- "${sources[@]}"
        fi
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
