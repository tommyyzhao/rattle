#!/bin/bash
# Runs Rattle's own prover tests with the native compiler: prover-mac.sh [TEST]... Logs go to build/prover.
cd "$(dirname "$0")/build/tree"; P=$(cd ../..; pwd); . ../../logic-args.sh
export RATTLE=${RATTLE:-$P/build/rattle} LOGIC_HASHES=$P/build/logic-hashes
libs=(); while read -r _ n f; do libs+=("$n" "$f"); done < <(grep ^FOLDER ../logic.txt)
out=$P/build/prover; rm -rf "$out"; mkdir -p "$out"
# The tests need bash 4's empty arrays, which macOS's bash 3.2 treats as unset.
ln -s "$P/../rattle/bazel" "$out/bazel"; mkdir "$out/tests"; for d in "$P"/../rattle/tests/*; do [ "$(basename "$d")" = prover ] || ln -s "$d" "$out/tests/"; done
cp -R tests/prover "$out/tests/"; sed -i '' 's/set -euo pipefail/set -eo pipefail/' "$out"/tests/prover/*.sh; sed -i "" "s/ulimit -v/: ulimit -v/; s/sed -i /sed -i.old /" "$out"/tests/prover/*.sh
# Bash 3.2 also keeps the quotes in ${a/'b'/'c'}.
perl -pi -e 's/\$\{(\w+)\/\x27([^\x27]*)\x27\/\x27([^\x27]*)\x27\}/\$(a=\x27$2\x27 b=\x27$3\x27; echo "\${$1\/\$a\/\$b}")/g' "$out"/tests/prover/*.sh
# Nor does it count from an array's end.
perl -pi -e 's/(\w+)\[-1\]/$1\[\${#$1\[\@\]}-1\]/g' "$out"/tests/prover/*.sh
tests=("$@"); [ $# -gt 0 ] || tests=(imports hypotheses inherited slices swapped unstated recorded linking owed doubled facts hidden large printing cutoff refusals)
for t in "${tests[@]}"; do
  start=$(date +%s)
  if bash $TRACE "$out/tests/prover/$t.sh" "$out/$t" "${libs[@]}" > "$out/$t.log" 2>&1; then r=ok; else r="FAILED ($?)"; fi
  echo "$r  $t  $(($(date +%s) - start)) s  $([ "$r" = ok ] || tail -3 "$out/$t.log")"; rm -rf "$out/$t"
done
