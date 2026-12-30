#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Compile and check on Apple Silicon. Publish the small Linux test inputs only on success.
set -euo pipefail
out=${1:?usage: pack-words.sh OUTPUT.tar.gz}
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
ARM64_WORDS_DIR=$(realpath "$stage")
export ARM64_WORDS_DIR
here=$(cd "$(dirname "$0")" && pwd)
bash "$here/add_checked.sh" "${RATTLE:-$here/../../../../../port-macos/build/rattle-a64}"
bash "$here/constants.sh"
bash "$here/float_carry.sh"
cp "$here"/{add_checked,constants,float_carry}.c "$here/run-words.sh" "$stage/"
# Only the C-facing symbols need the Darwin prefix removed. add_checked
# is called from inline assembly by its literal name on both platforms.
for name in constants float_carry; do
    sed -E 's/^\.globl _/.globl /; s/^_([A-Za-z0-9_]+):/\1:/' "$stage/$name.s" > "$stage/tmp"
    mv "$stage/tmp" "$stage/$name.s"
done
COPYFILE_DISABLE=1 tar --format ustar -czf "$stage/words.tar.gz" -C "$stage" run-words.sh {add_checked,constants,float_carry}.{c,s}
mv "$stage/words.tar.gz" "$out"
