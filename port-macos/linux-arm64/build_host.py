#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Cross-build only the native AnTT dependency for the Linux ARM64 CLI."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from host_id import build_id
from bootstrap import HERE, PORT, TARGET, TREE


def shim_names():
    source = (PORT / "antt-link/src/native_shims.rs").read_text()
    names = re.findall(r'unsafe extern "C" fn (rattle_shim_antt_[a-zA-Z0-9_]+)\(', source)
    if len(names) != 144 or len(set(names)) != len(names):
        raise ValueError("review the changed native AnTT interface")
    return "".join(name + "\n" for name in names)


def prepare(root, *, static_shims=False):
    (root / "antt").symlink_to(PORT.parent / "antt")
    (root / "rattle").symlink_to(TREE)
    host = root / "port-macos/linux-host"
    shutil.copytree(PORT / "antt-link", host, symlinks=True,
                    ignore=shutil.ignore_patterns("target"))
    manifest = host / "Cargo.toml"
    text = manifest.read_text()
    edits = [
        ('[lib]\ncrate-type = ["staticlib"]',
         'autolib = false\n\n[[bin]]\nname = "rattle-host"\npath = "src/main.rs"'),
        ('features = ["v2"]', 'features = ["v2"], optional = true'),
    ]
    for old, new in edits[1:] if static_shims else edits:
        if text.count(old) != 1:
            raise ValueError("unexpected antt-link manifest")
        text = text.replace(old, new)
    manifest.write_text(text)
    if static_shims:
        # LLVM calls the standard C entry points directly. Use the system
        # allocator, just as for the freestanding compiler's proof host.
        (host / "src/lib.rs").write_text("mod shims;\n")
        return host
    names = shim_names()
    (host / "shims.txt").write_text(names)
    with (host / "src/native_shims.rs").open("a") as file:
        file.write("\npub fn table() -> Vec<usize> { vec![\n")
        for name in names.splitlines():
            file.write(f"    {name} as *const () as usize,\n")
        file.write("] }\n")
    shutil.copyfile(HERE / "antt-host.rs", host / "src/main.rs")
    return host


def build(destination, *, static_shims=False):
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        root = Path(tmp)
        host = prepare(root, static_shims=static_shims)
        target = Path(os.environ.get("CARGO_TARGET_DIR", root / "target")).resolve()
        env = dict(os.environ, CARGO_TARGET_AARCH64_UNKNOWN_LINUX_MUSL_LINKER="rust-lld",
                   CARGO_PROFILE_RELEASE_STRIP="symbols")
        env.pop("RUSTUP_TOOLCHAIN", None)  # Use antt-link/rust-toolchain.toml.
        out = root / "out"
        out.mkdir()
        if static_shims:
            triple = "aarch64-unknown-linux-gnu"
            env.pop("CARGO_PROFILE_RELEASE_STRIP")
            subprocess.run(["cargo", "build", "--locked", "--release", "--target", triple,
                            "--target-dir", target, "--lib"], cwd=host, env=env, check=True)
            shutil.copy(target / triple / "release/libantt_link.a", out)
            out.rename(destination)
            return
        subprocess.run(["cargo", "rustc", "--locked", "--release", "--target", TARGET,
                        "--target-dir", target, "--bin", "rattle-host",
                        "--", "-C", "link-arg=--build-id=sha1"], cwd=host, env=env, check=True)
        shutil.copy(target / TARGET / "release/rattle-host", out)
        build_id(out / "rattle-host")
        shutil.copy(host / "shims.txt", out)
        out.rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--static-shims", action="store_true",
                        help="build a GNU/Linux archive for an LLVM-built stage zero")
    args = parser.parse_args()
    if args.destination.exists():
        parser.error("use a fresh destination")
    build(args.destination.resolve(), static_shims=args.static_shims)
