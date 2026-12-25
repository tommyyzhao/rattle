#!/bin/bash
# Runs inside the amd64 builder, under Rosetta: stages 2 and 3 of rattle/bootstrap.sh, from stage1.sh's output.
# It stops at the dev build, and skips the two O3 stages with their byte-for-byte comparison.
set -euo pipefail
cd /work/repo/rattle
[ "$(uname -m)" = x86_64 ] && [ -x build/stage1/bootstrap ]
(cd ../antt && rustup target add x86_64-unknown-linux-musl && cargo fetch --locked)
source bootstrap/steps.sh
if [ ! -x build/stage2/rattle ]; then
  rm -rf build/stage2; mkdir -p build/stage2
  echo "$(date +%T) Stage 2: compiling"
  compile_with_prover build/stage1/bootstrap build/stage2
  echo "$(date +%T) Stage 2: building the image"
  build_image
  echo "$(date +%T) Stage 2: linking"
  link build/stage1/bootstrap build/stage2 rattle --image $image
fi
rm -rf build/stage3; mkdir -p build/stage3
echo "$(date +%T) Stage 3"
optimize build/stage2/rattle build/stage3
link build/stage2/rattle build/stage3 rattle --image $image
echo "$(date +%T) Stage 3 is done"
ls -l build/stage{2,3}/rattle
sha256sum build/stage{2,3}/rattle
