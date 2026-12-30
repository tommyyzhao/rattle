#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
set -eu
cd "$(dirname "$0")"
mkdir -p .build
rustc --edition=2021 --target wasm32-unknown-unknown --crate-type cdylib \
  -C link-arg=--initial-memory=134217728 -C opt-level=3 -C panic=abort -C strip=symbols vm.rs -o .build/vm.wasm
