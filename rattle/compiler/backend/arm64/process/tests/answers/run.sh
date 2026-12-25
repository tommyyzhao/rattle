#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Checks what a reply of libSystem's leaves in X0, errno and memory.
set -e
here=$(cd "$(dirname "$0")" && pwd)
out=$(mktemp -d)
clang -O1 -Wall -o "$out/answers" "$here/answers.c" "$here/call.s"
"$out/answers"
