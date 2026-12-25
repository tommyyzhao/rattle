#!/bin/bash
# Downloads the seed, which is too big for the repository: the compiler's MIR, and that of the samples.
set -euo pipefail
cd "$(dirname "$0")"; mkdir -p build
url=${SEED_URL:-https://github.com/roscopeco/rattle/releases/download/macos-seed-3237c149/seed-3237c149.tar.xz}
sum=2d83c7c52f89f9ce25a4ab5929e7039b2f078f3f924f04295b84c5723da1e3d7
curl -fL --retry 3 -o build/seed.tar.xz "$url"
echo "$sum  build/seed.tar.xz" | shasum -a 256 -c -
tar xf build/seed.tar.xz
rm build/seed.tar.xz
