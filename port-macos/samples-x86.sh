#!/bin/bash
# Inside the amd64 builder: compile hello and every first program, run each, and compare it with its expected.txt.
mkdir -p build/try/src
printf '#![dialect(Rust)]\nfn main() { println!("hello from rattle, {}", 6 * 7); }\n' > build/try/src/hello.rt
start=$(date +%s%N); bash /port/try.sh hello build/try/src/hello.rt || exit 1
echo "hello compiled in $((($(date +%s%N) - start) / 1000000)) ms"; build/try/hello
pass=0; fail=0
for d in tests/first_programs/*/; do n=$(basename "$d")
  if ! bash /port/try.sh "$n" "$d/src/main.rt" > "build/try/$n.build" 2>&1; then echo "BUILD FAILED $n: $(head -3 "build/try/$n.build")"; fail=$((fail+1)); continue; fi
  timeout 60 "build/try/$n" > "build/try/$n.out" 2> "build/try/$n.err" < /dev/null; code=$?
  if cmp -s "build/try/$n.out" "$d/expected.txt"; then pass=$((pass+1)); echo "ok   $n (exit $code)"; else fail=$((fail+1)); echo "DIFF $n (exit $code): $(diff "build/try/$n.out" "$d/expected.txt" | head -4)"; fi
done
echo "passed $pass, failed $fail"
