# SPDX-License-Identifier: Apache-2.0
"""The logic that the compiler is built with, for each target: upstream's libraries, and the system's.

The compiler keeps each library's hash, for each target, and a step refuses any other logic. The language's prelude
names the calls of the build's system, through `RattleSystem`, which each system has its own of."""
import hashlib, os, struct
here = os.path.dirname(os.path.realpath(__file__))
repo = os.path.realpath(f"{here}/../../../..")

# What the prelude takes the calls of a build's system from, which statements may name.
STATED = {
    "x86_64-linux": [("RattleSystem", "logic/linux/system/src")],
    "aarch64-macos": [("RattleMacos", "logic/macos/calls/src"), ("RattleMacosSignatures", "logic/macos/signatures/src"),
                      ("RattleSystem", "logic/macos/system/src")],
}
# And what only crates' proofs import.
MORE = {
    "x86_64-linux": [],
    "aarch64-macos": [("RattleMacosHost", "logic/macos/host/src"), ("RattleMacosDescriptors", "logic/macos/descriptors/src")],
}
TARGET = os.environ.get("TARGET", "aarch64-macos")

def seed():
    with open(f"{repo}/port-macos/seed/logic.txt") as source:
        folders = [tuple(line.split()[1:3]) for line in source if line.startswith("FOLDER")]
    with open(f"{repo}/port-macos/seed/generated/build/compiler/proving/logic-hashes/src/lib.rt") as source:
        built = source.read()
    return folders, len(built.split('"', 1)[1].rsplit('"', 1)[0].splitlines())

def libraries(target=TARGET):
    """Each library's name and folder, in the tree that `layer.py` lays out. The stated ones come first, and each
    library may import only those before it, so the system's are just before the prelude's."""
    folders, stated = seed()
    at = [name for name, _ in folders].index("RattleGenerated")
    return folders[:at] + STATED[target] + folders[at:stated] + folders[stated:] + MORE[target]

def stated(target=TARGET):
    return seed()[1] + len(STATED[target])

def walk_error(error):
    raise error

def line(tree, name, folder, *, required=False):
    """A library's line, as Rattle's own build writes it: a hash of its `.antt` files, and their names."""
    at = f"{tree}/{folder}"
    files = os.walk(at, followlinks=True, onerror=walk_error if required else None)
    names = sorted((os.path.relpath(os.path.join(d, f), at) for d, _, ff in files
                    for f in ff if f.endswith(".antt")), key=lambda s: s.encode())
    if required and not names:
        raise ValueError(f"no .antt files for {name} in {at}")
    # The length prefix includes one zero byte per file. Stream the exact
    # same framing without holding a second copy of the entire library.
    size = sum(os.path.getsize(f"{at}/{f}") + 1 for f in names)
    digest = hashlib.sha256(struct.pack("<Q", size))
    for f in names:
        with open(f"{at}/{f}", "rb") as source:
            while chunk := source.read(65536):
                digest.update(chunk)
                size -= len(chunk)
        digest.update(b"\0")
        size -= 1
    if size: raise RuntimeError(f"{name} changed size while hashing")
    return f'{name} {digest.hexdigest()} {" ".join(names)}\n'

def hashes(tree, more=(), target=TARGET, *, required=False):
    return "".join(line(tree, n, p, required=required) for n, p in libraries(target) + list(more))

def built(tree, *, required=False):
    """The crate that the compiler keeps the stated logic's hashes in, as `logic-hashes/quote.sh` writes it: x86-64
    Linux's, and arm64 macOS's."""
    def lines(target):
        return "".join(line(tree, n, p, required=required) for n, p in libraries(target)[:stated(target)])
    return (f'#![dialect(Rust)]\npub const HASHES: &str = "{lines("x86_64-linux")}";\n'
            f'pub const MACOS_HASHES: &str = "{lines("aarch64-macos")}";\n')
