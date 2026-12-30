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


def regenerate(root):
    modules = {}
    for index, (name, expected) in enumerate(EXAMPLES.items()):
        folder = root / name
        source = (folder / f"{name}.rt").read_bytes()
        if source != (HERE / f"{name}.rt").read_bytes():
            raise ValueError(f"{name}: source differs from the distributed fixture")
        program = (folder / "program").read_bytes()
        leaf, functions = LEAVES["generate"](name, source, program)
        if functions != expected or (folder / "Validated.antt").read_bytes() != leaf.encode():
            raise ValueError(f"{name}: expected {expected} matching optimized leaf proofs")
        images, process, declarations = IMAGES["generate"](name, source, program, unique=True)
        IMAGES["match_images"](folder / "images", images, process)
        modules[f"Leaves{index}"] = (leaf, 2 * functions)
        modules[f"Process{index}"] = (process, declarations)
    return modules


def replay(checker, root):
    modules = regenerate(root)
    LEAVES["check_modules"](checker, modules)
    print(f"checked {sum(n for _, n in modules.values())} declarations in {len(modules)} regenerated modules")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checker", type=Path)
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    replay(args.checker.resolve(), args.bundle.resolve())
