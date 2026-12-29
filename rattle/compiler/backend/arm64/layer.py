#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""layer.py [--for-compiler] [FOLDER]: lays the compiler's sources out as links, for the target that TARGET names: by default arm64
macOS, in port-macos/build/arm64, or x86-64 Linux, in port-macos/build/x86.

For arm64, a file under `over/` stands in for the one at the same path in `rattle/`, or beside it, and `over/absent`
names those that it doesn't have. x86-64 Linux has `rattle/` as it is. FOLDER/rattle is then a whole tree of sources,
with what else a build or a proof reads beside it."""
import os, subprocess, sys, tempfile
from pathlib import Path
import logic
here = os.path.dirname(os.path.realpath(__file__))
repo = os.path.realpath(f"{here}/../../../..")
over = f"{here}/over"

def files(folder, skipping=(), *, required=False):
    for at, folders, names in os.walk(folder, onerror=logic.walk_error if required else None):
        folders[:] = [f for f in folders if os.path.join(at, f) not in skipping]
        for name in names: yield os.path.relpath(os.path.join(at, name), folder)

def wanted(target, *, for_compiler=False):
    overlays = target == "aarch64-macos"
    absent = set(Path(over, "absent").read_text().split()) if overlays else set()
    links = {f"rattle/compiler/{f}": f"{repo}/rattle/compiler/{f}" for f in files(f"{repo}/rattle/compiler", (over,))}
    for f in files(over) if overlays else ():
        if f != "absent": links[f"rattle/{f}"] = f"{over}/{f}"
    # `tests` is one link. `library` and `logic` have a link for each file, since their projects reach what the build
    # generates, which only this tree has, by relative paths.
    for name in ("library", "logic", "tests"):
        if name == "tests" and not (overlays and os.path.isdir(f"{over}/{name}")):
            links[f"rattle/{name}"] = f"{repo}/rattle/{name}"; continue
        for f in files(f"{repo}/rattle/{name}", required=for_compiler and name == "logic"):
            links.setdefault(f"rattle/{name}/{f}", f"{repo}/rattle/{name}/{f}")
    for f in absent:  # upstream's own, or this fails
        assert links[f"rattle/{f}"].startswith(f"{repo}/rattle/"), f; del links[f"rattle/{f}"]
    links["rattle/compiler/cli/src/launcher.hex"] = make_launcher(for_compiler=for_compiler)
    # What Rattle's own build generates, but for the hashes of the logic, which are of this tree's.
    for f in files(f"{repo}/port-macos/seed/generated/build"):
        links[f"rattle/build/{f}"] = f"{repo}/port-macos/seed/generated/build/{f}"
    links[f"rattle/{HASHES}"] = f"{repo}/port-macos/build/logic-hashes.rt"
    links["rattle/antt"] = f"{repo}/rattle/antt"  # where a project file looks for the library of antt
    links["antt"] = f"{repo}/antt"; links["x86-model"] = f"{repo}/x86-model"
    return links

HASHES = "build/compiler/proving/logic-hashes/src/lib.rt"

def make_launcher(*, for_compiler=False):
    """A new compiler embeds the launcher. An existing compiler already has its own copy."""
    to = Path(repo, "port-macos/build/launcher.hex")
    gate = Path(here, "gate")
    if not for_compiler and to.is_file():
        sources = [gate / f for f in ("gate.c", "make_calls.py", "build.sh")]
        sources.append(Path(repo, "port-macos/rattle-arm64/src/runtime.c"))
        calls = Path(here).parent / "runtime/src/calls.rt"
        if calls.exists():  # A partial tree for applications may omit the compiler's call table.
            sources.append(calls)
        installed = to.stat().st_mtime_ns
        if all(src.stat().st_mtime_ns <= installed for src in sources):
            return str(to)
    # Compiler builds must also see edits with restored timestamps. Keep the installed
    # file untouched if generation fails or produces the same bytes.
    to.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=to.parent) as work:
        candidate = Path(work, "launcher.hex")
        subprocess.run([gate / "build.sh", "--launcher", candidate], check=True)
        if to.is_symlink() or not to.exists() or candidate.read_bytes() != to.read_bytes():
            os.replace(candidate, to)
    return str(to)

FOLDERS = {"aarch64-macos": "arm64", "x86_64-linux": "x86"}

def lay_out(to=None, target=logic.TARGET, *, for_compiler=False):
    """Changes only the links that differ, so that whoever goes by a file's time sees what is new."""
    to = to or f"{repo}/port-macos/build/{FOLDERS[target]}"
    links = wanted(target, for_compiler=for_compiler)
    hashes_path = Path(links[f"rattle/{HASHES}"])
    for at, folders, names in os.walk(to, topdown=False):
        for name in folders + names:
            path = os.path.join(at, name); rel = os.path.relpath(path, to)
            if os.path.islink(path):
                if links.get(rel) == os.readlink(path): del links[rel]
                else: os.remove(path)
            elif os.path.isdir(path):
                if not os.listdir(path): os.rmdir(path)
            else: sys.exit(f"{path} is not a link, and is not from here")
    for rel, target in links.items():
        os.makedirs(os.path.dirname(f"{to}/{rel}"), exist_ok=True); os.symlink(target, f"{to}/{rel}")
    # Readers of the old crate must see its complete contents until they reopen it.
    hashes = logic.built(f"{to}/rattle", required=for_compiler).encode()
    if hashes_path.is_symlink() or not hashes_path.exists() or hashes_path.read_bytes() != hashes:
        with tempfile.TemporaryDirectory(dir=hashes_path.parent) as work:
            candidate = Path(work, hashes_path.name)
            candidate.write_bytes(hashes)
            os.replace(candidate, hashes_path)
    return f"{to}/rattle"

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--for-compiler", action="store_true",
                        help="require the logic libraries whose hashes the compiler embeds")
    parser.add_argument("folder", nargs="?", type=os.path.abspath)
    args = parser.parse_args()
    try:
        print(lay_out(args.folder, for_compiler=args.for_compiler))
    except (OSError, ValueError) as error:
        sys.exit(f"layer.py: {error}")
