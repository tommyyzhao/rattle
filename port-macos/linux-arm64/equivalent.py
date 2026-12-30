#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prove two exact-source programs agree at their Linux write boundaries."""
import argparse
from hashlib import sha256
from pathlib import Path

from verified import HERE, IMAGES, LEAVES, prepare, read_bundle
import write_image


def compare(checker, left, right):
    modules = {}
    terms = []
    writes = []
    buffers = []
    imports = IMAGES["READ_IMPORTS"] + write_image.IMPORTS
    imports += "from IntegerFlags.Write use content, window, packed\nfrom std.Path use sym, ◌∙◌\n"
    stamps = []
    for prefix, initial, (source, directory) in (("Left", "s", left), ("Right", "other", right)):
        files = read_bundle(source, directory, exact=True)
        (name, term), = LEAVES["functions"](prepare(source).decode()).items()
        terms.append(term)
        # Use disjoint names even when both builds have the same symbol.
        theorem = f"stdout_{name}"
        local = f"checked_{prefix}"
        imports += f"from IntegerFlags.{prefix}Program use {local}\n"
        program = files["Program.antt"].decode().replace(theorem, local)
        modules[prefix + "Leaf"] = (files["Leaf.antt"].decode(), 2)
        modules[prefix + "Program"] = (program, 1)
        _, intro, pc = write_image.execution(files["program"], IMAGES["HEADER"], IMAGES["ENTRY"],
                                             term, True, initial)
        writes.append(f"({intro}\n    output frame out 0x{pc:X} result)")
        buffers.append(f"({intro}\n    window u.bytes)")
        # Different declarations can produce identical standalone programs.
        # Identify both inputs as well as the executable in the report.
        for filename in ("function.rt", "linked.elf", "program"):
            stamps.append(f"-- {prefix} {filename} SHA256 {sha256(files[filename]).hexdigest()}")

    # Each exact theorem proves its concrete write (field 4), postcondition
    # (9) and uniqueness (10). The kernel has to accept the right-hand
    # postcondition as evidence for the left-hand uniqueness premise.
    module = LEAVES["with_literals"](imports, terms) + "\n".join(stamps) + f"""

pub agreement : (s other : Machine) (payload : Bytes) →
  {writes[0]}
  × {writes[1]}
  × (value (input payload 0) (input payload 8) {terms[1]} ≡
     value (input payload 0) (input payload 8) {terms[0]})
  × ({buffers[0]} ≡ {buffers[1]})
unfolding trace emit load stored extent decode decode_more decode_richer
agreement s other payload =
  let lhs = checked_Left s payload in
  let rhs = checked_Right other payload in
  let eq = lhs.10 (value (input payload 0) (input payload 8) {terms[1]}) rhs.9 in
  (lhs.4, rhs.4, eq, content lhs.4.5 ∙ sym (ap packed eq) ∙ sym (content rhs.4.5))
"""
    modules["Agreement"] = (module, 1)
    LEAVES["check_modules"](checker, modules)
    return module


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("left_source", type=Path)
    parser.add_argument("left_directory", type=Path)
    parser.add_argument("right_source", type=Path)
    parser.add_argument("right_directory", type=Path)
    parser.add_argument("--checker", type=Path, default=HERE.parents[1] / "antt-linux")
    args = parser.parse_args()
    proof = compare(args.checker.resolve(), (args.left_source.read_bytes(), args.left_directory),
                    (args.right_source.read_bytes(), args.right_directory))
    print("proved write agreement", sha256(proof.encode()).hexdigest())
