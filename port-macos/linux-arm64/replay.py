#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Recheck the example bundle against local sources in one fresh AnTT invocation."""
import argparse
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
IMAGES = runpy.run_path(str(HERE / "exit-image.py"))
LEAVES = IMAGES["V"]
EXAMPLES = {"witness": 1, "wordmath": 3, "chains": 4}


def regenerate(root, *, exact=False):
    modules = {}
    for index, (name, expected) in enumerate(EXAMPLES.items()):
        folder = root / name
        source = (folder / f"{name}.rt").read_bytes()
        if source != (HERE / f"{name}.rt").read_bytes():
            raise ValueError(f"{name}: source differs from the distributed fixture")
        program = (folder / "program").read_bytes()
        leaf, functions = LEAVES["generate"](name, source, program, loaded=True)
        archived = (folder / "Validated.antt").read_bytes()
        # Accept byte-identical earlier certificates but always recheck
        # the strengthened theorem against the supplied ELF.
        if archived != leaf.encode():
            legacy, _ = LEAVES["generate"](name, source, program)
            if archived != legacy.encode():
                raise ValueError(f"{name}: mismatched optimized leaf proofs")
        if functions != expected:
            raise ValueError(f"{name}: expected {expected} matching optimized leaf proofs")
        images, process, declarations = IMAGES["generate"](name, source, program, unique=True)
        IMAGES["match_images"](folder / "images", images, process)
        if exact:
            # Require the archive's original proofs and binaries first.
            # Strengthen the regenerated process theorem for each function.
            bound, process, count = IMAGES["generate"](
                name, source, program, unique=True, exact_functions=True)
            if bound != images or count != declarations:
                raise ValueError(f"{name}: source binding changed the image set")
        modules[f"Leaves{index}"] = (leaf, 3 * functions)
        modules[f"Process{index}"] = (process, declarations)
    return modules


def replay(checker, root, *, exact=False):
    modules = regenerate(root, exact=exact)
    LEAVES["check_modules"](checker, modules)
    print(f"checked {sum(n for _, n in modules.values())} declarations in {len(modules)} regenerated modules")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checker", type=Path)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--exact-source", action="store_true",
                        help="also prove each complete function declaration's UTF-8 bytes")
    args = parser.parse_args()
    replay(args.checker.resolve(), args.bundle.resolve(), exact=args.exact_source)
