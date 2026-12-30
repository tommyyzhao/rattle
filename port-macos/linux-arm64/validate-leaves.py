#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Validate optimized u64 leaf functions from Rattle expressions and linked ELF words."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

from native_elf import layout

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1] / "rattle/compiler/backend/arm64/model/tests/flags"
FUNCTION = re.compile(
    r"#\[inline\(never\)\]\s+pub\s+fn\s+([a-z][a-z0-9_]*)"
    r"\s*\(\s*a\s*:\s*u64\s*,\s*b\s*:\s*u64\s*\)\s*->\s*u64\s*"
    r"(?:ensures\s+[a-z]+\s*\{[^{}]*\}\s*)*"
    r"\{\s*([^{}]+|if\s+[ab]\s*<\s*[ab]\s*\{\s*[ab]\s*\}\s*else\s*\{\s*[ab]\s*\})\s*\}"
)
ARGS = {"a": "first", "b": "second"}
OPS = {"add": "plus", "sub": "minus", "mul": "times"}


BITS = {"&": "and", "|": "or", "^": "xor"}


# Decimal literals only. Bound the token length before conversion, then
# check the exact u64 limit. No source spelling is passed through to AnTT.
OPERAND = r"(?:[ab]|0|[1-9][0-9]{0,19})"


def operand(token):
    if token in ARGS:
        return ARGS[token]
    if not re.fullmatch(OPERAND, token) or int(token) >= 1 << 64:
        raise ValueError("expected an unsigned 64-bit decimal operand")
    return f"(literal {int(token)})"


def with_literals(header, expressions):
    # Keep existing proof bundles byte-replayable.
    if any("(literal " in term for term in expressions):
        header = header.replace("times, choose", "times, choose, literal")
    if any(term in ("and_ab", "or_ab", "xor_ab") for term in expressions):
        header = header.replace("times, choose", "times, choose, and_ab, or_ab, xor_ab")
        header += "from Prim.Native.Nat use bit_and, bit_or, bit_xor\n"
        header += ("from native.Bits use bit_and_comm, bit_or_comm, bit_xor_comm, "
                   "bit_and-mod-two-pow, bit_or-mod-two-pow, bit_xor-mod-two-pow\n")
    return header


def bit_facts(expr):
    if expr not in ("and_ab", "or_ab", "xor_ab"):
        return ""
    op = "bit_" + expr[:-3]
    return f", {op}_comm a b, {op}-mod-two-pow 64 a b"


def expression(body):
    bits = re.fullmatch(r"a\s*([&|^])\s*b", body)
    if bits:
        return BITS[bits[1]] + "_ab"
    select = re.fullmatch(r"if\s+([ab])\s*<\s*([ab])\s*\{\s*([ab])\s*\}\s*else\s*\{\s*([ab])\s*\}", body)
    if select:
        return "(choose " + " ".join(ARGS[x] for x in select.groups()) + ")"
    operation = rf"wrapping_(add|sub|mul)\s*\(\s*({OPERAND})\s*\)"
    chain = re.fullmatch(rf"([ab])(?:\s*\.\s*{operation}){{0,16}}", body)
    if not chain:
        raise ValueError(f"unsupported expression: {body!r}")
    term = ARGS[chain[1]]
    for op, arg in re.findall(operation, body):
        term = f"({OPS[op]} {term} {operand(arg)})"
    return term


def functions(text):
    # Match a complete prefix, never search for declarations inside an
    # arbitrary module. The unconfined I/O driver is outside the claim.
    source = re.sub(r"\A(?://[^\n]*\n)*", "", text).lstrip()
    result = {}
    while source.startswith("#[inline(never)]"):
        match = FUNCTION.match(source)
        if not match or match[1] in result:
            raise ValueError("unsupported or duplicate leaf declaration")
        result[match[1]] = expression(match[2].strip())
        source = source[match.end():].lstrip()
    if not result or not source.startswith("#[unconfined]\nfn main() {"):
        raise ValueError("expected only pure leaves followed by the I/O driver")
    return result


def symbols(elf, wanted, *, prefix=None, max_bytes=256):
    # Parse the exact same immutable bytes for both metadata and instructions.
    start, size, _ = layout(elf)
    shoff, = struct.unpack_from("<Q", elf, 40)
    stride, count = struct.unpack_from("<HH", elf, 58)
    if stride != 64 or shoff + count * stride > len(elf):
        raise ValueError("invalid section table")
    sections = [struct.unpack_from("<IIQQQQIIQQ", elf, shoff+i*stride) for i in range(count)]
    sym, = [s for s in sections if s[1] == 2]
    strings = sections[sym[6]]
    if sym[9] != 24 or strings[1] != 3 or any(s[4]+s[5] > len(elf) for s in (sym, strings)):
        raise ValueError("invalid symbol or string table")
    names = elf[strings[4]:strings[4]+strings[5]]
    found = {}
    for off, info, _, section, pc, length in struct.iter_unpack("<IBBHQQ", elf[sym[4]:sym[4]+sym[5]]):
        name = names[off:names.index(b"\0", off)]
        if name not in wanted:
            if prefix is not None and name.startswith(prefix):
                raise ValueError(f"unexpected symbol: {name!r}")
            continue
        code = sections[section]
        if (name in found or info != 0x12 or code[1] != 1 or code[2] & 6 != 6
                or code[3] != code[4] or not (start <= pc and pc + length <= start + size)
                or not (code[3] <= pc and pc + length <= code[3]+code[5])
                or not 0 < length <= max_bytes or length % 4 or pc % 4):
            raise ValueError(f"invalid or unsupported function: {name!r}")
        found[name] = (pc, struct.unpack_from(f"<{length//4}I", elf, pc))
    if prefix is None and found.keys() != wanted.keys():
        raise ValueError(f"missing symbols: {wanted.keys()-found.keys()}")
    return found


HEADER = """-- SPDX-License-Identifier: Apache-2.0
from Arm64.Decode use decode, decode_more
from Arm64.Execute use Machine, load
from Arm64.Richer use decode_richer
from Arm64.State use reg
from IntegerFlags.Linked use extent
from IntegerFlags.Translation use correct, run, value, replay, outcome, next_pc, first, second, plus, minus, times, choose
from native.Bits use zero-bit_or
from Prim.Native.Nat use ℕ
from std.List use [], ◌∷◌
from std.Path use refl, ◌≡◌
"""


def generate(crate, source, elf):
    wanted = {f"{crate}::{name}".encode(): expr for name, expr in functions(source.decode()).items()}
    return generate_at(source, elf, wanted, symbols(elf, wanted))


def generate_at(source, elf, wanted, targets):
    module = with_literals(HEADER, wanted.values()) + f"\n-- Source SHA256 {sha256(source).hexdigest()}\n-- ELF SHA256 {sha256(elf).hexdigest()}\n"
    for index, (name, expr) in enumerate(wanted.items()):
        pc, code = targets[name]
        sequence = ", ".join(f"0x{x:08X}" for x in code)
        module += f"""
-- {name.decode()}
pub leaf_{index} : (s : Machine) → correct s 0x{pc:X} [ {sequence} ] {expr}
unfolding run extent value decode decode_more decode_richer load
leaf_{index} s =
  let a = reg s.registers 7 in
  let b = reg s.registers 6 in
  (grind_qf only (zero-bit_or a, zero-bit_or b, zero-bit_or (value a b {expr}){bit_facts(expr)}),
    refl, omega, refl, refl, refl, refl, refl, refl, refl, refl, refl, refl)
"""
        address = "s.registers.pc"
        loads = []
        for word in code:
            loads.append(f"load 4 {address} s.bytes ≡ 0x{word:08X}")
            address = f"(next_pc {address})"
        premises = " →\n    ".join(loads)
        names = [f"w{i}" for i in range(len(code))]
        module += f"""
pub placed_{index} : (s : Machine) →
    {premises} →
    outcome s (replay [ {sequence} ] s) {expr}
unfolding replay value decode decode_more decode_richer
placed_{index} s {' '.join(names)} =
  let a = reg s.registers 7 in
  let b = reg s.registers 6 in
  rw ({', '.join(names)})
    (grind_qf only (zero-bit_or a, zero-bit_or b, zero-bit_or (value a b {expr}){bit_facts(expr)}),
      refl, omega, refl, refl, refl, refl, refl, refl, refl, refl, refl, refl)
"""
    return module, len(targets)


def validate(checker, source, exe, output=None):
    elf = exe.read_bytes()
    module, count = generate(source.stem, source.read_bytes(), elf)
    check_module(checker, module, 2 * count)
    if output:
        with output.open("x") as file:
            file.write(module)
    print(f"{source.name}: proved {count} leaf functions, ELF SHA256 {sha256(elf).hexdigest()}")


def check_module(checker, module, declarations):
    check_modules(checker, {"Validated": (module, declarations)})


def check_modules(checker, modules):
    if not modules or any(not re.fullmatch(r"[A-Z][a-zA-Z0-9]*", name) for name in modules):
        raise ValueError("expected named proof modules")
    with tempfile.TemporaryDirectory(dir=PROJECT.parent) as tmp:
        root = Path(tmp)
        shutil.copy(PROJECT / "antt-project.json", root)
        shutil.copytree(PROJECT / "src", root / "src")
        lib = root / "src/Lib.antt"
        lib.write_text("".join(f"pub mod {name}\n" for name in modules) + lib.read_text())
        for name, (module, _) in modules.items():
            with (root / f"src/{name}.antt").open("x") as file:
                file.write(module)
        result = subprocess.run([checker, "check", "--no-cache", "src"], cwd=root, timeout=240,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        lines = result.stdout.splitlines()
        for name, (_, declarations) in modules.items():
            accepted = f"src/{name}.antt: {declarations} declaration(s) admitted, 0 rejected, 0 with holes"
            if result.returncode != 0 or lines.count(accepted) != 1 or "0 not," not in result.stdout:
                raise ValueError(result.stdout[:2500])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checker", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("executable", type=Path)
    parser.add_argument("--emit", type=Path)
    args = parser.parse_args()
    validate(args.checker.resolve(), args.source, args.executable, args.emit)
