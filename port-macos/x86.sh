#!/bin/bash
# Runs a command in the amd64 builder, in the repository's copy, with no network.
port=$(cd "$(dirname "$0")" && pwd)
exec docker run --rm -i --network none --platform linux/amd64 -v rattle-work:/work -v "$port:/port:ro" -w /work/repo/rattle rattle-builder-amd64 "$@"
