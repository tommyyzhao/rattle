#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
cd "$(dirname "$0")"
[[ $(uname -sm) == "Linux aarch64" ]]
case $(getconf PAGESIZE) in 4096|16384) ;; *) echo 'unsupported page size' >&2; exit 1 ;; esac
tmp=$(mktemp -d .link.XXXXXXXX)
trap 'rm -rf "$tmp"' EXIT
cc -O2 -Wall -Wextra -Werror -fPIC -pthread -c runtime.c -o "$tmp/runtime.o"
extra=()
if [[ ${2:-} == --shims ]]; then
    [[ $1 == --native && $# == 3 && -f $3 ]]
    extra=("$3" -ldl -Wl,--build-id=sha1)
fi
cc -pthread -pie -Wl,-z,noexecstack,-z,max-page-size=16384 -s obj/*.o "$tmp/runtime.o" "${extra[@]}" -lm -o "$tmp/frontend"
if [[ ${1:-} != --native && ! -d lib ]]; then
    ulimit -s 65536
    python3 -I -S - "$tmp" <<'PY'
from pathlib import Path
import sys
sys.path.insert(0, "source/port-macos/linux-arm64")
from bootstrap import bodies, install_library
work = Path(sys.argv[1]).resolve()
bodies(work / "frontend", work, library=True)
install_library(work, work)
(work / "lib").rename("lib")
PY
fi
mv "$tmp/runtime.o" runtime.o
mv "$tmp/frontend" frontend
