#!/bin/bash
# Runs inside the arm64 builder: stages 0 and 1 of rattle/bootstrap.sh, with antt native to arm64.
# The repository's copy lives in /work. Stage 1's output is an x86-64 Linux executable.
# Run it again to resume: stage0.sh keeps every step that it finished.
set -euo pipefail
[ -d /work/repo/.git ] || git clone --quiet --no-hardlinks file:///src /work/repo
cd /work/repo/rattle
git checkout --quiet -- bootstrap
# bootstrap.sh links antt with an allocator in x86 assembly. This antt only runs here, so build it as
# antt's README says, with the stock mimalloc. Cargo has to run before steps.sh sets its flags.
if [ ! -x build/cargo/release/antt ]; then
  echo "$(date +%T) Stage 0"
  (cd ../antt && cargo build --release --locked --package antt)
  install -D ../antt/target/release/antt build/cargo/release/antt
fi
source bootstrap/steps.sh
mkdir -p build/stage1
export ANTT_CACHE_DIR=$PWD/build/stage1/antt-cache
echo "$(date +%T) generating sources"
generate_sources
bootstrap/mounts/generate.sh
echo "$(date +%T) Stage 1, with ${JOBS:-default} jobs"
compile_with_antt build/stage1/bootstrap
echo "$(date +%T) Stage 1 is done"
ls -l build/stage1/bootstrap
sha256sum build/stage1/bootstrap
