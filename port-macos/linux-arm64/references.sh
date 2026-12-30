#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Build static Linux ARM64 Rust oracles without a cross sysroot.
set -euo pipefail
cd "$(dirname "$0")/.."
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
for name in term budget rate; do
    src=examples/rate/reference.rs
    if [[ $name != rate ]]; then
        sed '/^#\[unconfined\]$/d' "examples/$name/main.rt" > "$out/main.rs"
        sed '/^#\[derive(Drop)\]$/d' "examples/$name/$name.rt" > "$out/$name.rs"
        src=$out/main.rs
    fi
    rustc --edition=2024 -O -C overflow-checks=yes -C strip=symbols \
        --target aarch64-unknown-linux-musl -C linker=rust-lld "$src" -o "$out/$name-rust"
done
COPYFILE_DISABLE=1 tar -czf references.tar.gz -C "$out" term-rust budget-rust rate-rust
