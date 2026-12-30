#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package the Linux AnTT binary, AArch64 model and standalone leaf validation scripts."""
import argparse
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parents[2]
PORT = Path("port-macos/linux-arm64")
MODEL = Path("rattle/compiler/backend/arm64/model")
FLAGS = MODEL / "tests/flags"


def pack(checker, archive):
    files = [Path(p) for p in ("LICENSE", "NOTICE", "rattle/NOTICE", "antt/NOTICE.md", "antt/LICENSE",
                                "antt/lib", "rattle/logic/semantics/integers", "rattle/logic/semantics/ieee")]
    files.extend(MODEL / p for p in ("antt-project.json", "src"))
    files.extend(FLAGS / p for p in ("antt-project.json", "src", "README.md", "test-flags.py",
                                     "test-linked.py", "optimizer-flags.txt"))
    files.extend(PORT / p for p in ("NATIVE.md", "validate-leaves.py", "compile-leaves.sh", "test-leaves.py",
                                    "exit-image.py", "write_image.py", "test-exit-image.py", "native_elf.py", "wordmath.rt", "witness.rt", "chains.rt", "witness.py"))
    for path in (ROOT / "antt/third_party").rglob("*"):
        if path.is_file() and path.name.startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE", "UNLICENSE")):
            files.append(path.relative_to(ROOT))

    def normalize(info):
        if "__pycache__" in Path(info.name).parts or info.name.endswith((".pyc", ".DS_Store")):
            return None
        info.uid = info.gid = info.mtime = 0
        info.uname = info.gname = ""
        info.mode = 0o755 if info.isdir() or info.name.endswith((".sh", "/antt-linux")) else 0o644
        info.pax_headers = {}
        return info

    with tarfile.open(archive, "x:xz", preset=2, dereference=True) as bundle:
        bundle.add(checker, "leaf-check/antt-linux", filter=normalize)
        # The integer and IEEE projects refer to the repository's second
        # mount of the same standard library through rattle/antt/lib.
        alias = tarfile.TarInfo("leaf-check/rattle/antt/lib")
        alias.type = tarfile.SYMTYPE
        alias.linkname = "../../antt/lib"
        alias.mode = 0o777
        bundle.addfile(alias)
        for path in sorted(files):
            bundle.add(ROOT / path, "leaf-check/" + str(path), filter=normalize)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checker", type=Path)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    pack(args.checker, args.archive)
