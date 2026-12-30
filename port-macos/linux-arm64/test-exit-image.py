#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the small ELF executables and challenge the proof with valid wrong code."""
import argparse
from itertools import product
from pathlib import Path
import random
import runpy
import struct
import subprocess

MODULE = runpy.run_path(str(Path(__file__).with_name("exit-image.py")))
MASK = (1 << 64) - 1
CASES = {
    "witness/add_words": lambda a, b: a + b,
    "wordmath/difference": lambda a, b: a - b,
    "wordmath/product": lambda a, b: a * b,
    "wordmath/larger": max,
    "chains/double_plus": lambda a, b: a + a + b,
    "chains/undo": lambda a, b: a,
    "chains/next_product": lambda a, b: a * b + a,
    "chains/minimum": min,
}


def exercise(root, stdout=False):
    edges = (0, 1, 255, 256, (1 << 63) - 1, 1 << 63, MASK - 1, MASK)
    rng = random.Random(478)
    pairs = list(product(edges, repeat=2)) + [(rng.getrandbits(64), rng.getrandbits(64)) for _ in range(64)]
    for name, expected in CASES.items():
        path = root / name
        for a, b in pairs:
            result = subprocess.run([path], input=struct.pack("<QQ", a, b), timeout=5, capture_output=True)
            value = expected(a, b) & MASK
            code = 0 if stdout else value & 255
            output = struct.pack("<Q", value) if stdout else b""
            if result.returncode != code or result.stdout != output or result.stderr:
                raise ValueError((name, a, b, result.returncode, expected(a, b) & 255))
        for length in range(16):
            result = subprocess.run([path], input=bytes(length), timeout=5, capture_output=True)
            if result.returncode != 125 or result.stdout or result.stderr:
                raise ValueError((name, length))
        if stdout:
            with open("/dev/full", "wb") as full:
                failed = subprocess.run([path], input=bytes(16), stdout=full, timeout=5)
            if failed.returncode != 126:
                raise ValueError((name, "write failure", failed.returncode))
        print(f"{name}: {path.stat().st_size} bytes, {len(pairs)} pairs and all short lengths passed")


def contract_controls(root, checker):
    for crate, label, before, after in (
        ("witness", "add_words", "(a + b)", "(a * b)"),
        ("wordmath", "larger", "b ≤ a → result ≡ a", "a ≤ b → result ≡ a"),
        ("chains", "undo", "result ≡ a }", "result ≡ b }"),
    ):
        src = Path(__file__).with_name(crate + ".rt").read_text()
        code = (root / crate / label).read_bytes()
        expr = MODULE["V"]["functions"](src)[label]
        for bad in (False, True):
            text = src
            if bad:
                text = text.replace(before, after, 1)
                if label == "larger":
                    text = text.replace("a ≤ b → result ≡ b", "b ≤ a → result ≡ b", 1)
            claim = MODULE["contracts"](text)[label]
            proof = MODULE["proof"](label, code, expr, claim)
            try:
                MODULE["V"]["check_module"](checker, MODULE["CONTRACT_IMPORTS"] + proof, 4)
            except ValueError as error:
                if not bad or f"file_{label}`" not in str(error):
                    raise
            else:
                if bad:
                    raise ValueError(f"accepted false postcondition for {label}")
        print("rejected false postcondition for", label)


def read_controls(root, checker):
    code = (root / "witness/add_words").read_bytes()
    source = Path(__file__).with_name("witness.rt").read_text()
    contract = MODULE["contracts"](source)["add_words"]
    module = MODULE["READ_IMPORTS"] + MODULE["proof"](
        "add_words", code, "(plus first second)", contract, compose=True)
    check = MODULE["V"]["check_module"]
    check(checker, module, 5)
    for label, original, wrong in (
        ("wrong input offset", "input payload 8", "input payload 0"),
        ("wrong complete count", "returned t payload 16", "returned t payload 15"),
        ("wrong short count", "returned t payload n", "returned t payload 16"),
    ):
        # Change the statement, retaining the original trace and file bytes.
        altered = module.replace(original, wrong, 1)
        if altered == module:
            raise ValueError("missing control: " + label)
        try:
            check(checker, altered, 5)
        except ValueError as error:
            if "process_add_words`" not in str(error):
                raise
        else:
            raise ValueError("accepted " + label)
        print("rejected", label)


def write_controls(root, checker, call_leaf=False):
    import write_image
    binary = (root / "witness/add_words").read_bytes()
    source = Path(__file__).with_name("witness.rt").read_text()
    claim = MODULE["contracts"](source)["add_words"]
    controls = [
        ("original", 0, 0), ("wrong store value", -15, 0xF800003F),
        ("wrong output fd", -14, 0xD2800040), ("short output", -13, 0xD2800082),
        ("wrong syscall", -12, 0xD28007E8), ("wrong success status", -10, 0xD1001C00),
        ("wrong error status", -6, 0xD2800FA0),
    ]
    imports = MODULE["READ_IMPORTS"] + write_image.IMPORTS
    if call_leaf:
        imports += write_image.CALL_IMPORTS
        controls.extend([
            ("missing frame store", -21, 0xF800009F),
            ("wrong return slot", -19, 0xF840049E),
            ("wrong return register", -18, 0xD65F0080),
            ("fallthrough into trap", -18, 0x14000001),
        ])
    for label, index, replacement in controls:
        changed = bytearray(binary)
        if index:
            struct.pack_into("<I", changed, index * 4, replacement)
        proof = write_image.proof("add_words", changed, "(plus first second)", claim,
                                  MODULE["HEADER"], MODULE["ENTRY"], call_leaf)
        try:
            MODULE["V"]["check_module"](checker, imports + proof, 1)
        except ValueError as error:
            if not index or "stdout_add_words`" not in str(error):
                raise
            print("rejected", label, flush=True)
        else:
            if index:
                raise ValueError("accepted " + label)


def uniqueness_controls(root, checker):
    # A one-sided maximum still satisfies the repeated clause. Proving
    # the original expression and the weaker contract alone would pass.
    import write_image
    source = Path(__file__).with_name("wordmath.rt").read_text()
    expr = MODULE["V"]["functions"](source)["larger"]
    binary = (root / "wordmath/larger").read_bytes()
    imports = MODULE["READ_IMPORTS"] + write_image.IMPORTS + write_image.CALL_IMPORTS
    check = MODULE["V"]["check_module"]
    predicate, reason = MODULE["contracts"](source)["larger"]
    weak = predicate.replace("a ≤ b → result ≡ b", "b ≤ a → result ≡ a")
    if weak == predicate:
        raise ValueError("missing maximum clause")
    for claim, unique in ((predicate, True), (weak, False), (weak, True)):
        proof = write_image.proof("larger", binary, expr, (claim, reason), MODULE["HEADER"],
                                  MODULE["ENTRY"], call_leaf=True, unique=unique)
        try:
            check(checker, imports + proof, 1)
        except ValueError as error:
            if claim != weak or not unique or "stdout_larger`" not in str(error):
                raise
            print("rejected underdetermined maximum after confirming its remaining clause")
        else:
            if claim == weak and unique:
                raise ValueError("accepted underdetermined maximum")


def controls(root, checker):
    read_controls(root, checker)
    contract_controls(root, checker)
    data = (root / "witness/add_words").read_bytes()
    offset = MODULE["HEADER"]
    good = MODULE["proof"]("add_words", data, "(plus first second)")
    MODULE["V"]["check_module"](checker, MODULE["IMPORTS"] + good, 4)
    for label, index, replacement in (
        ("read_fd", 0, 0xD2800020), ("branch", 6, 0xB5000020), ("operand", 9, 0xF8400026),
        ("exit_call", -5, 0xD2800BC8), ("error_code", -3, 0xD2800F80), ("entry", None, 0x4000EC),
    ):
        if index is None:
            # Change only the raw file words supplied to the kernel. Bypass
            # the Python header check to exercise the independent ELF claim.
            proof = good.replace("0x004000E8", f"0x{replacement:08X}")
        else:
            damaged = bytearray(data)
            struct.pack_into("<I", damaged, offset + index * 4 if index >= 0 else index * 4, replacement)
            proof = MODULE["proof"]("add_words", damaged, "(plus first second)")
        try:
            MODULE["V"]["check_module"](checker, MODULE["IMPORTS"] + proof, 4)
        except ValueError as error:
            if "_add_words`" not in str(error):
                raise
        else:
            raise ValueError(f"accepted mutated {label}")
        print(f"rejected {label}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--checker", type=Path)
    parser.add_argument("--proof-only", action="store_true")
    parser.add_argument("--stdout", action="store_true", help="check full-width write images")
    parser.add_argument("--call", action="store_true", help="test full linked functions with virtual return frames")
    parser.add_argument("--unique", action="store_true", help="also challenge the uniqueness obligation")
    args = parser.parse_args()
    if args.unique:
        args.call = True
    if args.call:
        args.stdout = True
    if not args.proof_only:
        exercise(args.root.resolve(), args.stdout)
    if args.checker:
        if args.unique:
            uniqueness_controls(args.root, args.checker.resolve())
        if args.stdout:
            write_controls(args.root, args.checker.resolve(), args.call)
        else:
            controls(args.root, args.checker.resolve())
    elif args.proof_only:
        parser.error("--proof-only requires --checker")
