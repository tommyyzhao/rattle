#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The example replay must reject edits, missing files and miscounted modules."""
from pathlib import Path
import argparse
import shutil
import tempfile

from replay import EXAMPLES, LEAVES, regenerate


def test(checker, root):
    modules = regenerate(root)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "bundle"
        shutil.copytree(root, folder)
        for loaded in (False, True):
            for name in EXAMPLES:
                case = folder / name
                text, _ = LEAVES["generate"](name, (case / f"{name}.rt").read_bytes(),
                                             (case / "program").read_bytes(), loaded=loaded)
                certificate = case / "Validated.antt"
                certificate.chmod(0o600)
                certificate.write_text(text)
            if regenerate(folder) != modules:
                raise ValueError("old and new archives must replay identical strengthened modules")
        print("both saved formats regenerate the same proofs", flush=True)
        for path in ("wordmath/wordmath.rt", "chains/program", "witness/Validated.antt",
                     "wordmath/images/Validated.antt", "chains/images/undo"):
            file = folder / path
            original = file.read_bytes()
            file.chmod(0o600)
            file.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
            try:
                regenerate(folder)
            except ValueError:
                print(f"rejected edit to {path}", flush=True)
            else:
                raise ValueError(f"accepted edit to {path}")
            file.write_bytes(original)
        (folder / "witness/images/add_words").unlink()
        try:
            regenerate(folder)
        except ValueError as error:
            if "unexpected executable" not in str(error):
                raise
        else:
            raise ValueError("missing executable was accepted")
    check = LEAVES["check_modules"]
    check(checker, modules)
    last = "Process2"
    module, n = modules[last]
    for bad in ((module, n + 1), (module + "\npub false_claim : 0 ≡ 1\nfalse_claim = refl\n", n + 1)):
        try:
            check(checker, {**modules, last: bad})
        except ValueError:
            continue
        raise ValueError("invalid final module was accepted")
    print("missing executable, wrong admission count and false declaration rejected")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checker", type=Path)
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    test(args.checker.resolve(), args.bundle.resolve())
