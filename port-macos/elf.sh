#!/bin/bash
# Build the samples with the ELF-producing compiler from build.sh.
set -euo pipefail
P=$(cd "$(dirname "$0")" && pwd)
R=$(realpath "${1:?usage: elf.sh COMPILER}")
cd "$P/build/tree"
if [[ ! -e tests ]]; then ln -s "$P/../rattle/tests" tests; fi
shopt -s nullglob
samples=(tests/first_programs/*/)
if (( ${#samples[@]} == 0 )); then echo "no first programs" >&2; exit 1; fi
O="$P/build/elf"
mkdir -p "$O"
stage=$(mktemp -d "$O/.stage.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
L=library
one() { "$R" build --unproved --target x86_64-linux --crate-name "$1" --output "$stage/$1" --library-crates core,os,access,heap,global,alloc,std \
  core=$L/core/src/lib.rt os=$L/os/src/lib.rt,core access=$L/access/src/lib.rt,core,os \
  heap=$L/heap/src/lib.rt,core,access,os global=$L/global/src/lib.rt,core alloc=$L/alloc/src/lib.rt,core,global \
  std=$L/std/src/lib.rt,core,access,alloc,global,heap,os "$1=$2,core,std" 2>&1 | sed '/no theorem covers/d'; }
for d in "${samples[@]}"; do
  name=$(basename "$d")
  one "$name" "${d}src/main.rt"
  python3 "$P/check_elf.py" "$stage/$name"
done
for d in "${samples[@]}"; do
  name=$(basename "$d")
  mv -f "$stage/$name" "$O/$name"
done
echo "${#samples[@]} x86-64 ELF headers checked"
