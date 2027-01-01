#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prove two exact-source programs agree at their Linux write boundaries."""
import argparse
from hashlib import sha256
from pathlib import Path

from verified import HERE, IMAGES, LEAVES, machine_modules, prepare, read_bundle, read_compact
import write_image


def compare(checker, left, right, *, left_call=False, right_call=False,
            left_compact=False, right_compact=False):
    modules = {}
    terms = []
    writes = []
    buffers = []
    imports = IMAGES["READ_IMPORTS"] + write_image.IMPORTS
    imports += "from IntegerFlags.Write use content, window, packed\nfrom std.Path use sym, ◌∙◌\n"
    stamps = []
    if left_call or right_call:
        import verified_call
        imports += "from IntegerFlags.Call use invoke, compose, returned_value, then_add, then_sub, then_mul\n"
    fields = []
    for prefix, initial, (source, directory), nested, compact in (
            ("Left", "s", left, left_call, left_compact),
            ("Right", "other", right, right_call, right_compact)):
        if nested:
            files = verified_call.read_bundle(source, directory, compact=compact)
            term, intro, pc = verified_call.trace_of(files, initial)
            theorem = "nested"
            fields.append((3, 11, 12))
        else:
            files = read_compact(source, directory) if compact else read_bundle(source, directory, exact=True)
            (name, term), = LEAVES["functions"](prepare(source).decode()).items()
            _, intro, pc = write_image.execution(files["program"], IMAGES["HEADER"], IMAGES["ENTRY"],
                                                 term, True, initial)
            theorem = f"stdout_{name}"
            fields.append((4, 9, 10))
        terms.append(term)
        # Use disjoint names even when both builds have the same symbol.
        local = f"checked_{prefix}"
        imports += f"from IntegerFlags.{prefix}Program use {local}\n"
        generate = verified_call.machine_modules if nested else machine_modules
        pair = generate(files, prefix=prefix)
        program, count = pair[prefix + "Program"]
        pair[prefix + "Program"] = (program.replace(theorem, local), count)
        modules.update(pair)
        writes.append(f"({intro}\n    output frame out 0x{pc:X} result)")
        buffers.append(f"({intro}\n    window u.bytes)")
        # Different declarations can produce identical standalone programs.
        # Identify both inputs as well as the executable in the report.
        for filename in ("function.rt", "program") if compact else ("function.rt", "linked.elf", "program"):
            stamps.append(f"-- {prefix} {filename} SHA256 {sha256(files[filename]).hexdigest()}")

    # The two theorem layouts have different projections. The kernel checks
    # both concrete writes and uses the right contract to prove uniqueness
    # on the left. A coincidental match on samples cannot suffice.
    (lw, _, unique), (rw, claim, _) = fields
    extra = " value invoke compose Arm64.RicherRuns.load_bytes Arm64.RicherRuns.stored" if left_call or right_call else ""
    module = LEAVES["with_literals"](imports, terms) + "\n".join(stamps) + f"""

pub agreement : (s other : Machine) (payload : Bytes) →
  {writes[0]}
  × {writes[1]}
  × (value (input payload 0) (input payload 8) {terms[1]} ≡
     value (input payload 0) (input payload 8) {terms[0]})
  × ({buffers[0]} ≡ {buffers[1]})
unfolding trace emit load stored extent decode decode_more decode_richer{extra}
agreement s other payload =
  let lhs = checked_Left s payload in
  let rhs = checked_Right other payload in
  let eq = lhs.{unique} (value (input payload 0) (input payload 8) {terms[1]}) rhs.{claim} in
  (lhs.{lw}, rhs.{rw}, eq, content lhs.{lw}.5 ∙ sym (ap packed eq) ∙ sym (content rhs.{rw}.5))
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
    parser.add_argument("--left-call", action="store_true", help="left bundle contains a helper call")
    parser.add_argument("--right-call", action="store_true", help="right bundle contains a helper call")
    parser.add_argument("--left-compact", action="store_true", help="read a compact source and ELF on the left")
    parser.add_argument("--right-compact", action="store_true", help="read a compact source and ELF on the right")
    args = parser.parse_args()
    proof = compare(args.checker.resolve(), (args.left_source.read_bytes(), args.left_directory),
                    (args.right_source.read_bytes(), args.right_directory), left_call=args.left_call, right_call=args.right_call,
                    left_compact=args.left_compact, right_compact=args.right_compact)
    print("proved write agreement", sha256(proof.encode()).hexdigest())
