#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# The input kit or compiler stage must already be linked.
set -euo pipefail
native=false
if [[ ${1:-} == --native ]]; then native=true; shift; fi
if [[ $# != 2 ]]; then echo "usage: $0 [--native] LINKED_KIT NEW_ARCHIVE.tar.gz" >&2; exit 2; fi
kit=$(cd "$1" && pwd -P)
root=$(cd "$(dirname "$0")/../.." && pwd -P)
tmp=$(mktemp -d "$(dirname "$2")/.pack.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
out=$tmp/rattle-linux
mkdir -p "$out/notices"
if "$native"; then
    cp "$kit"/{front,core.rti,core.rtc,std.rti,std.rtc} "$out"
    cp "$kit"/{core,os,access,heap,global,alloc,std}.object "$out"
    cp "$root"/port-macos/linux-arm64/{compile-native.sh,NATIVE.md,witness.rt} "$out"
    if [[ -d $kit/mir ]]; then
        cp "$root"/port-macos/linux-arm64/{object-cache.py,prepare-library.sh} "$out"
        cp "$root"/port-macos/linux-arm64/{wordmath,chains}.rt "$out"
        chmod 755 "$out/prepare-library.sh"
        mkdir "$out/mir"
        cp "$kit"/mir/{core,os,access,heap,global,alloc,std}.rtb "$out/mir"
        chmod 644 "$out"/mir/*.rtb
        if [[ -d $kit/optimized ]]; then
            mkdir "$out/optimized"
            cp "$kit"/optimized/{inputs,objects,core.object,os.object,access.object,heap.object,global.object,alloc.object,std.object} "$out/optimized"
            chmod 644 "$out"/optimized/*
            (cd "$out" && sha256sum --quiet -c optimized/inputs && cd optimized && sha256sum --quiet -c objects)
        fi
    fi
    chmod 755 "$out"/{front,compile-native.sh}
    chmod 644 "$out"/*.{object,rti,rtc}
else
    mkdir "$out/lib"
    cp "$kit"/{frontend,rattle-arm64,compile.sh,backend.sh,object-cache.py,runtime.o} "$out"
    cp "$kit"/lib/{core,std}.{rti,rtc} "$kit"/lib/{core,os,access,heap,global,alloc,std}.rtb "$out/lib"
    chmod 755 "$out"/{frontend,rattle-arm64,compile.sh}
fi
cp "$root"/{LICENSE,NOTICE} "$root/port-macos/linux-arm64/README.md" "$out"
(
    cd "$root"
    shopt -s globstar nullglob
    cp --parents rattle/NOTICE rattle/{library,compiler,third_party}/**/{LICENSE,COPYING,NOTICE,UNLICENSE}* \
        "$out/notices/"
)
tar --format=gnu --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner \
    -C "$tmp" -cf - rattle-linux | gzip -n > "$tmp/application.tar.gz"
ln -T "$tmp/application.tar.gz" "$2"
