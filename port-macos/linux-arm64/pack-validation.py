#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package the Linux AnTT binary, AArch64 model and standalone leaf validation scripts."""
import argparse
from pathlib import Path
import tarfile
import runpy

ROOT = Path(__file__).resolve().parents[2]
PORT = Path("port-macos/linux-arm64")
MODEL = Path("rattle/compiler/backend/arm64/model")
FLAGS = MODEL / "tests/flags"


def pack(checker, archive, source=False):
    files = [Path(p) for p in ("LICENSE", "NOTICE", "rattle/NOTICE", "antt/NOTICE.md", "antt/LICENSE",
                                "antt/lib", "rattle/logic/semantics/integers", "rattle/logic/semantics/ieee")]
    files.extend(MODEL / p for p in ("antt-project.json", "src"))
    files.extend(FLAGS / p for p in ("antt-project.json", "src", "README.md", "test-flags.py",
                                     "test-linked.py", "optimizer-flags.txt"))
    files.extend(PORT / p for p in ("NATIVE.md", "verified.py", "verified_call.py", "nested.rt", "scaled.rt", "test-call.py", "test-native-call.py", "test-delivered.py", "equivalent.py", "test-verified.py", "affine.rt", "offset.rt", "xor.rt",
                                    "replay.py", "test-replay.py", "validate-leaves.py", "verify-shims.py", "verify-overflow.py", "standalone.py", "compile-leaves.sh", "test-leaves.py",
                                    "exit-image.py", "write_image.py", "test-exit-image.py", "native_elf.py", "test-overflow.py",
                                    "verify-dbm-witness.py", "verify-dbm-paths.py", "dbm_callers.py", "dbm_handoff.py", "test-dbm-receipt.py", "dbm_witness.rt", "test-dbm-witness.py",
                                    "slot_image.py", "test-slot-image.py",
                                    "wordmath.rt", "witness.rt", "chains.rt", "witness.py"))
    for path in (ROOT / "antt/third_party").rglob("*"):
        if path.is_file() and path.name.startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE", "UNLICENSE")):
            files.append(path.relative_to(ROOT))

    if source:
        # Include exactly the Linux logic inputs expected by this checkout,
        # including generated files. Never ship previously checked answers.
        logic = MODEL.parent / "logic.py"
        rules = runpy.run_path(str(ROOT / logic))
        rules["hashes"](str(ROOT / "rattle"), target="x86_64-linux", required=True)
        files.extend([logic, Path("port-macos/seed/logic.txt"),
                      Path("port-macos/seed/generated/build/compiler/proving/logic-hashes/src/lib.rt")])
        for _, folder in rules["libraries"]("x86_64-linux"):
            # The seed manifest also refers to ../antt from the Rattle tree.
            dep = Path("rattle") / folder
            if folder.startswith("../antt/"):
                dep = Path(folder[3:])
            if dep.is_absolute() or ".." in dep.parts:
                raise ValueError(f"unexpected logic path {folder}")
            if not any(dep == path or path in dep.parents for path in files):
                files.append(dep)
        files.extend(Path("rattle/library/core") / p for p in ("src", "specs", "proofs"))
        files.extend(PORT / p for p in ("compile-native.sh", "host_id.py", "prove-witness.py",
                                       "verified-batch.py", "test-batch.py", "test-standalone.py", "test-native-link.py", "test-compact.py", "test-compact-batch.py", "verify-cli.py", "CLI.md"))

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
    parser.add_argument("--source", action="store_true", help="include native source and contract proof inputs")
    args = parser.parse_args()
    pack(args.checker, args.archive, args.source)
