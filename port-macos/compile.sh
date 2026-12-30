#!/bin/bash
# compile.sh [--proved|--incremental] FILE.rt [OUTPUT]: compiles a program to a macOS executable with Rattle's own generator and linker.
# --proved selects the baseline generator. All modes skip program proofs. FILE may start with `#![dialect(Rust)]`.
# It needs build/rattle-a64, which build-arm64.sh or from-seed.sh makes. The standard library is compiled once, into
# build/std, and again when the compiler or the library's sources change. THREADS is how many threads the compiler may
# use, by default one for each processor. With IS_FRESH=1, build/std is taken as it is, without that look at the sources.
# --incremental uses the baseline generator and rebuilds on each line of standard input until EOF.
set -euo pipefail
case "${1:-}" in
  --proved) level=(--baseline); shift ;;
  --incremental) level=(--baseline --incremental); shift ;;
  *) level=(-O3) ;;
esac
[ $# -ge 1 ] || { sed -n 2,3p "$0"; exit 2; }
file=$(realpath "$1"); name=${1##*/}; name=${name%.*}; name=${name//[^a-zA-Z0-9_]/_}
out=${2:-${1%.*}}
case "$out" in
  */*) dir=${out%/*}; out=$(realpath "${dir:-/}")/${out##*/} ;;
  *) out=$(pwd -P)/$out ;;
esac
script=$(realpath "$0")
cd "${script%/*}"
std=$PWD/build/std; rattle=$PWD/build/rattle-a64
common=(--target aarch64-macos --library-crates core,os,access,global,alloc,heap,std)

cd build/arm64/rattle
# Keep the shared lock across exec. Even a caller that opts out of
# validation needs the same library for the duration of its build.
exec 9>> "$std.lock"
if [ -n "${IS_FRESH:-}" ]; then
  perl -e 'open(F, ">&=9") or die $!; flock(F, 1) or die $!'
else
  # The validator uses only the standard library. Skip site initialization
  # and keep project modules out of its import path.
  python3 -I -S ../../../stdlib-cache.py "$std" "$rattle" "${common[@]}"
fi
library=(); for crate in core os access global alloc heap std; do library+=("$crate=$std/$crate.rti"); done
exec "$rattle" build --unproved "${common[@]}" "${level[@]}" ${THREADS:+--threads "$THREADS"} --crate-name "$name" --output "$out" \
  "${library[@]}" "$name=$file,core,std,alloc,os,access,heap,global"
