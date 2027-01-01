#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Validate optimized u64 leaf functions from Rattle expressions and linked ELF words."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from native_elf import layout, symbols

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


LOAD_IMPORTS = """from Prim.Native.Nat use ◌-◌
from native.Bool use leb, ltb
from native.List use get_or
from std.Bool use cond, ◌&&◌
from std.Option use some, none
"""


def loaded_proof(index, expr, pc, code, elf, *, base=0, label="loaded"):
    """Discharge placed_N from the raw bytes at a mapped address."""
    offset = pc - base
    if offset < 0 or not code or offset + 4 * len(code) > len(elf):
        raise ValueError("incomplete linked function")
    raw = elf[offset:offset + 4 * len(code)]
    sequence = ", ".join(f"0x{x:08X}" for x in code)
    installed = f"""    let s = record initial {{
        registers = record initial.registers {{ pc = {pc} }};
        bytes = λ p. let k = p - {pc} in
            cond (leb {pc} p && ltb k {len(raw)})
                (get_or [ {", ".join(map(str, raw))} ] k 0) (initial.bytes p);
    }} in"""
    return f"""
pub {label}_{index} : (initial : Machine) →
{installed}
    let result = replay [ {sequence} ] s in
    (outcome s result {expr}) × elim result [
        none ↦ (some s ≡ none)
        | some t ↦ (t.registers.x 27 ≡ initial.registers.x 27)
    ]
unfolding load replay decode decode_more decode_richer
{label}_{index} initial =
{installed}
    (placed_{index} s {" ".join(["refl"] * len(code))}, refl)
"""


def generate(crate, source, elf, *, loaded=False):
    wanted = {f"{crate}::{name}".encode(): expr for name, expr in functions(source.decode()).items()}
    return generate_at(source, elf, wanted, symbols(elf, wanted), loaded=loaded)


def generate_at(source, elf, wanted, targets, *, loaded=False):
    module = with_literals(HEADER, wanted.values()) + f"\n-- Source SHA256 {sha256(source).hexdigest()}\n-- ELF SHA256 {sha256(elf).hexdigest()}\n"
    if loaded:
        module += LOAD_IMPORTS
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
        if loaded:
            module += loaded_proof(index, expr, pc, code, elf)
    return module, len(targets)


def validate(checker, source, exe, output=None):
    elf = exe.read_bytes()
    module, count = generate(source.stem, source.read_bytes(), elf, loaded=True)
    check_module(checker, module, 3 * count)
    if output:
        with output.open("x") as file:
            file.write(module)
    print(f"{source.name}: proved {count} leaf functions, ELF SHA256 {sha256(elf).hexdigest()}")


class ProofRejected(ValueError):
    """A complete AnTT check refused declarations in the requested module."""

    def __init__(self, output, name):
        super().__init__(output[:2500])
        # AnTT puts the declaration first on wrapped errors and last on
        # short ones. Ignore continuations, notes and later cascade errors.
        self.declaration = None
        location = re.compile(rf"src/{re.escape(name)}\.antt:[1-9][0-9]*:[1-9][0-9]*: (\w+): (.*)")
        for line in output.splitlines():
            match = location.fullmatch(line)
            if not match or match[1] in ("warning", "note"):
                continue
            if match[1] in ("NoProofFound", "TypeMismatch", "RewriteNoOccurrence", "TacticRefused"):
                first = re.match(r"in `(\w+)`: ", match[2])
                last = re.search(r" \(in `(\w+)`\)$", match[2])
                if first or last:
                    self.declaration = (first or last)[1]
            break


def expect_rejection(checker, module, declarations, lemma):
    try:
        check_module(checker, module, declarations)
    except ProofRejected as error:
        if error.declaration == lemma:
            return
        raise ValueError(f"expected primary refusal in {lemma}, got {error.declaration}: {error}") from error
    raise ValueError(f"accepted mutated proof for {lemma}")


def check_module(checker, module, declarations, *, timeout=240):
    check_modules(checker, {"Validated": (module, declarations)}, timeout=timeout)


def check_modules(checker, modules, *, timeout=240):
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
        result = subprocess.run([checker, "check", "--no-cache", "src"], cwd=root, timeout=timeout,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        lines = result.stdout.splitlines()
        summaries = [line for line in lines if " checked together:" in line]
        summary = re.fullmatch(
            r"antt-project\.json: 1 library checked together: [1-9][0-9]* module\(s\)(, 1 with errors)?, "
            r"([0-9]+) declaration\(s\) admitted, ([0-9]+) not, in [0-9]+\.[0-9]+ s",
            summaries[0]) if len(summaries) == 1 else None
        expected = sum(count for _, count in modules.values())
        for name, (_, declarations) in modules.items():
            prefix = f"src/{name}.antt: "
            reports = [line for line in lines if line.startswith(prefix)]
            report = re.fullmatch(
                re.escape(prefix) + r"([0-9]+) declaration\(s\) admitted, ([0-9]+) rejected, 0 with holes",
                reports[0]) if len(reports) == 1 else None
            if report and summary and int(report[1]) + int(report[2]) == declarations:
                if (result.returncode == 0 and report[2] == summary[3] == "0"
                        and not summary[1] and int(summary[2]) >= expected):
                    continue
                if (result.returncode == 1 and len(modules) == 1 and summary[1]
                        and int(summary[2]) >= int(report[1]) and int(report[2]) > 0
                        and report[2] == summary[3]):
                    raise ProofRejected(result.stdout, name)
            raise ValueError(f"AnTT check failed (exit {result.returncode}): {result.stdout[:2500]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checker", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("executable", type=Path)
    parser.add_argument("--emit", type=Path)
    args = parser.parse_args()
    validate(args.checker.resolve(), args.source, args.executable, args.emit)
