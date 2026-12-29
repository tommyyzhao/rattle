#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the native checker and print the dylib that Cargo actually reported."""
import json
import os
from pathlib import Path
import subprocess


def main():
    root = Path(__file__).resolve().parent / "antt-link"
    name = "libantt_link.dylib"
    # Always let Cargo check the path dependencies, build scripts and generated
    # shims. An old file in target/release may belong to another build.
    # Rust embeds source locations in release builds too. Use the pinned
    # nightly's per-package remapping so checkout paths stay out of the image.
    command = [
        "cargo", "-Ztrim-paths", "--config", 'profile.release.trim-paths="all"',
        "rustc", "--locked", "--release", "--lib", "--crate-type", "cdylib",
        "--message-format=json-render-diagnostics", "--quiet", "--",
        "-C", f"link-arg=-Wl,-install_name,@executable_path/{name}",
    ]
    # mimalloc v2 compiles __DATE__ and __TIME__ into its version string.
    # Give Clang the same epoch in both builds, even on different days.
    env = dict(os.environ, SOURCE_DATE_EPOCH="0")
    output = subprocess.check_output(command, cwd=root, env=env)
    libraries = []
    for line in output.splitlines():
        event = json.loads(line)
        if event["reason"] != "compiler-artifact" or Path(event["manifest_path"]) != root / "Cargo.toml":
            continue
        libraries.extend(Path(f) for f in event["filenames"] if Path(f).name == name)
    if len(libraries) != 1 or not libraries[0].is_file():
        raise SystemExit(f"expected one {name} from {root}, got {libraries}")
    print(libraries[0])


if __name__ == "__main__":
    main()
