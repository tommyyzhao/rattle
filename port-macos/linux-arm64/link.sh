#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
cd "$(dirname "$0")"
[[ $(uname -sm) == "Linux aarch64" ]]
case $(getconf PAGESIZE) in 4096|16384) ;; *) echo 'unsupported page size' >&2; exit 1 ;; esac
tmp=$(mktemp -d .link.XXXXXXXX)
trap 'rm -rf "$tmp"' EXIT
cc -O2 -Wall -Wextra -Werror -fPIC -pthread -c runtime.c -o "$tmp/runtime.o"
cc -pthread -pie -Wl,-z,noexecstack,-z,max-page-size=16384 -s obj/*.o "$tmp/runtime.o" -lm -o "$tmp/frontend"
mv "$tmp/runtime.o" runtime.o
mv "$tmp/frontend" frontend
