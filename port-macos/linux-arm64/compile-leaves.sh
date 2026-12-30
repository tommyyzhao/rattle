#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Publish a complete source, executable and leaf proof together or none of them.
set -euo pipefail
mode=--release
if [[ ${1:-} == --strict ]]; then mode=--strict; shift; fi
images=false
contract=()
case ${1:-} in
    --images) images=true; shift ;;
    --contracts|--compose|--stdout|--call|--unique) images=true; contract=("$1"); shift ;;
esac
if [[ $# != 4 ]]; then
    echo "usage: $0 [--strict] [--images|--contracts|--compose|--stdout|--call|--unique] OPTIMIZER_KIT ANTT FILE.rt NEW_DIRECTORY" >&2
    exit 2
fi
here=$(cd "$(dirname "$0")" && pwd -P)
kit=$1
checker=$2
source=$3
dest=$4
name=${source##*/}
if [[ ! $name =~ ^[a-z][a-z0-9_]*\.rt$ || -e $dest || -L $dest ]]; then
    echo "expected a lowercase crate filename and a fresh output directory" >&2
    exit 2
fi
tmp=$(mktemp -d "$(dirname -- "$dest")/.leaf.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
cp -- "$source" "$tmp/$name"
"$kit/compile-native.sh" "$mode" "$tmp/$name" "$tmp/program"
python3 -Es "$here/validate-leaves.py" "$checker" "$tmp/$name" "$tmp/program" --emit "$tmp/Validated.antt"
if "$images"; then
    python3 -Es "$here/exit-image.py" "$checker" "$tmp/$name" "$tmp/program" "$tmp/images" "${contract[@]}"
fi
mv -T -- "$tmp" "$dest"
