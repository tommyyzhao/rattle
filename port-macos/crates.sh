#!/bin/bash
# crates.sh: writes seed/crates.txt, each crate of the arm64 compiler with its root and what it depends on, from the
# BUILD files of the tree that `layer.py` lays out. Run it after a change to those.
set -euo pipefail
cd "$(dirname "$0")"; list=$PWD/seed/crates.txt; steps=$(realpath ../rattle/bootstrap/steps.sh)
cd build/arm64/rattle; ln -sfn "$(realpath ../../../../rattle/bazel)" bazel; trap 'rm -f bazel' EXIT
set +u; source "$steps"; new=$(mktemp)
for crate in $(crates compiler/cli/rattle); do
  echo "$(name "$crate")" "$(root "$crate")" $(for on in $(dependencies "$crate"); do name "$on"; done)
done > "$new"
[ "$(wc -l < "$new")" -gt 200 ] || { echo "too few crates" >&2; exit 1; }
cat "$new" > "$list"; rm "$new"
