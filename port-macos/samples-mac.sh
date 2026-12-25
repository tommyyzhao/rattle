#!/bin/bash
# Compiles hello and every first program natively, runs each, and compares its output with expected.txt.
# PANICS are the six whose README says that they end in a panic.
cd "$(dirname "$0")"; out=${OUT:-build/samples}; mkdir -p "$out"
PANICS=" bowling_night dungeon_crawl grocery_receipt matrix_product meter_ring_buffer weekly_timesheet "
pass=0; fail=0
for d in ../rattle/tests/first_programs/*/; do n=$(basename "$d")
  if ! ./mac.sh "seed/samples/$n.bodies" "$out/$n" > "$out/$n.build" 2>&1; then echo "BUILD FAILED $n: $(head -5 "$out/$n.build")"; fail=$((fail+1)); continue; fi
  perl -e 'alarm 60; exec @ARGV' "$out/$n" > "$out/$n.out" 2> "$out/$n.err" < /dev/null; code=$?
  want=0; [[ "$PANICS" == *" $n "* ]] && want=132
  if cmp -s "$out/$n.out" "$d/expected.txt" && [ $code = $want ]; then pass=$((pass+1)); else fail=$((fail+1)); echo "DIFF $n (exit $code, wanted $want): $(diff "$out/$n.out" "$d/expected.txt" | head -4) $(head -2 "$out/$n.err") $(tail -3 "$out/$n.build")"; fi
done
echo "passed $pass, failed $fail"
