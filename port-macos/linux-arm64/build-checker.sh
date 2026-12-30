#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Cross-build the repository's AnTT CLI for offline validation on Linux.
set -euo pipefail
if [[ $# != 1 ]]; then echo "usage: $0 NEW_ANTT_BINARY" >&2; exit 2; fi
root=$(cd "$(dirname "$0")/../../antt" && pwd -P)
target=aarch64-unknown-linux-musl
output=$1
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/tools"
ln -s "$root/third_party" "$tmp/third_party"
cp -R "$root"/{Cargo.lock,Cargo.toml,rust-toolchain.toml,crates,kernels} "$tmp/"
cp -R "$root/tools/agda2antt" "$tmp/tools/"
# The standard binary links a C allocator. Use the same CLI entry point
# with Rust's system allocator so rust-lld and the musl target suffice.
mkdir -p "$tmp/crates/antt-cli/src/bin"
cat > "$tmp/crates/antt-cli/src/bin/antt-linux.rs" <<'RS'
#![forbid(unsafe_code)]
fn main() -> std::process::ExitCode {
    antt_cli::run(None)
}
RS
(
    cd "$tmp"
    unset RUSTUP_TOOLCHAIN CARGO_TARGET_DIR
    export CARGO_TARGET_AARCH64_UNKNOWN_LINUX_MUSL_LINKER=rust-lld
    export CARGO_PROFILE_RELEASE_STRIP=symbols
    cargo build --locked --release --target "$target" -p antt-cli --bin antt-linux
)
install -m 755 "$tmp/target/$target/release/antt-linux" "$output"
