#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Measures how much stack each function of libSystem uses, and that it keeps what Apple's convention says.
set -e
here=$(cd "$(dirname "$0")" && pwd)
out=$(mktemp -d)
clang -O1 -Wall -o "$out/frames" "$here/frames.c" "$here/measure.s"
"$out/frames"
