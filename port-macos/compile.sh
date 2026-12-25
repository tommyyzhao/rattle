#!/bin/bash
# compile.sh [--proved] FILE.rt [OUTPUT]: compiles a program to a macOS executable with Rattle's own generator and linker.
# With --proved it takes the generator whose code is proved, which is slower. FILE may start with `#![dialect(Rust)]`.
# It needs build/rattle-a64, which build-arm64.sh makes.
set -euo pipefail
level=-O3; [ "${1:-}" != --proved ] || { level=--baseline; shift; }
[ $# -ge 1 ] || { sed -n 2,3p "$0"; exit 2; }
file=$(realpath "$1"); name=$(basename "$1"); name=${name%.*}; name=${name//[^a-zA-Z0-9_]/_}
out=${2:-${1%.*}}; out=$(realpath "$(dirname "$out")")/$(basename "$out"); cd "$(dirname "$0")"
library=(); while read -r crate root needs; do needs=${needs% }
  case " core os access global alloc heap std " in *" $crate "*) library+=("$crate=$root${needs:+,${needs// /,}}");; esac
done < seed/crates.txt
cd build/arm64/rattle
exec ../../rattle-a64 build --unproved --target aarch64-macos $level --library-crates core,os,access,global,alloc,heap,std --crate-name "$name" --output "$out" \
  "${library[@]}" "$name=$file,core,std,alloc,os,access,heap,global"
