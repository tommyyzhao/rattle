#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Identical code generation for uncached builds and cache misses.
set -euo pipefail
kit=$1 tmp=$2 name=$3 passes=$4
shift 4
"$kit/rattle-arm64" ir-linux "$name" "$tmp/app.ll" "$@"
opt -passes="$passes" "$tmp/app.ll" -o "$tmp/app.bc"
llc -O2 -relocation-model=pic -filetype=obj "$tmp/app.bc" -o "$tmp/app.o"
