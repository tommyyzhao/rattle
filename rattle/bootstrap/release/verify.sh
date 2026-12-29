#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Check an unpacked Linux release, including the links sha256sum cannot describe.
set -euo pipefail
export LC_ALL=C
cd "${1:-$(dirname "$0")}"

crates=(access alloc core global heap os std)
for crate in "${crates[@]}"; do
  [ -f "std/$crate.rto" ] || { echo "missing std/$crate.rto" >&2; exit 1; }
done
expected_links() {
  for crate in "${crates[@]}"; do
    printf 'l std/%s.rts %s.rto\0' "$crate" "$crate"
  done
}
# Include every non-regular entry except directories. Never follow the links.
find . ! -type d ! -type f -printf '%y %P %l\0' | sort -z | cmp -s - <(expected_links) ||
  { echo "unexpected Linux package links or file types" >&2; exit 1; }

# Recompute the inventory so that added files and removed files both fail.
find . -type f ! -path ./SHA256SUMS -printf '%P\0' | sort -z | xargs -0 -r sha256sum -b -- | cmp - SHA256SUMS ||
  { echo "Linux package contents differ from SHA256SUMS" >&2; exit 1; }
