#!/bin/bash
# compile.sh [--proved|--incremental] FILE.rt [OUTPUT]: compiles a program to a macOS executable with Rattle's own generator and linker.
# With --proved it takes the generator whose code is proved, which is slower. FILE may start with `#![dialect(Rust)]`.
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
file=$(realpath "$1"); name=$(basename "$1"); name=${name%.*}; name=${name//[^a-zA-Z0-9_]/_}
out=${2:-${1%.*}}; out=$(realpath "$(dirname "$out")")/$(basename "$out"); cd "$(dirname "$0")"
std=$PWD/build/std; rattle=$PWD/build/rattle-a64
common=(--target aarch64-macos --library-crates core,os,access,global,alloc,heap,std)

precompile() {
  local new crate root needs need below
  new=$(mktemp -d "$std.XXXXXX"); trap "rm -rf '$new'" EXIT; touch "$new/stamp"
  while read -r crate root needs; do
    case " core os access global alloc heap std " in *" $crate "*) ;; *) continue;; esac
    below=(); for need in $needs; do below+=(--interface "$new/$need.rti" --codegen-interface "$new/$need.rtc"); done
    "$rattle" interface "${common[@]}" --crate-name "$crate" ${below[@]+"${below[@]}"} --output "$new/$crate.rti" --codegen-output "$new/$crate.rtc" "$root"
    "$rattle" bodies "${common[@]}" --crate-name "$crate" ${below[@]+"${below[@]}"} --output "$new/$crate.rtb" --export-output "$new/$crate.rtg" "$root"
    "$rattle" object "${common[@]}" --crate-name "$crate" ${below[@]+"${below[@]}"} --baseline --output "$new/$crate.rto" "$root"
  done < ../../../seed/crates.txt
  rm -rf "$std"; mv "$new" "$std"
}

cd build/arm64/rattle
is_stale() { [ -z "${IS_FRESH:-}" ] || return 1; [ ! -e "$std/stamp" ] || [ "$std/stamp" -ot "$rattle" ] || [ -n "$(find -L library -name '*.rt' -newer "$std/stamp" -print -quit)" ]; }
if is_stale; then
  # One at a time: the lock lasts as long as this shell's descriptor 9.
  exec 9> "$std.lock"; perl -e 'open(F, ">&=9"); flock(F, 2)'
  if is_stale; then precompile; fi
  exec 9>&-
fi
library=(); for crate in core os access global alloc heap std; do library+=("$crate=$std/$crate.rti"); done
exec "$rattle" build --unproved "${common[@]}" "${level[@]}" ${THREADS:+--threads "$THREADS"} --crate-name "$name" --output "$out" \
  "${library[@]}" "$name=$file,core,std,alloc,os,access,heap,global"
