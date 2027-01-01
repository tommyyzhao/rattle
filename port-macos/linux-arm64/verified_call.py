#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify a two-function optimized ARM64 process, including a direct call."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import runpy
import struct
import subprocess
import tempfile
from typing import NamedTuple

from verified import CRATE, FILES, HERE, IMAGES, LEAVES, checked_leaf, compact_image, prepare, program_module, publish
from native_elf import overflow_address
from write_image import WRITE, DONE, words


class Tail(NamedTuple):
    witness: str
    chained: bool

    def expression(self, term):
        return f"(compose {term} {self.witness})" if self.chained else f"(plus {term} {self.witness})"


def parse(source):
    # Keep the call explicit in the checked source. Substitute its body
    # only for the existing expression parser and private retention driver.
    raw = source.decode()
    prefix = re.match(r"\A(?://[^\n]*\n)*", raw).end()
    first = LEAVES["FUNCTION"].match(raw, prefix)
    if not first:
        raise ValueError("expected a pure helper")
    helper, body = first[1], first[2].strip()
    inner, outer = raw[:first.end()], raw[first.end():]
    second = LEAVES["FUNCTION"].fullmatch(outer.strip())
    if not second or second[1] == helper:
        raise ValueError("expected a distinct caller")
    call = f"{helper}(a, b)"
    expression = second[2].strip()
    operation = rf"\.wrapping_(add|sub|mul)\(({LEAVES['OPERAND']})\)"
    if not expression.startswith(call) or not re.fullmatch(rf"(?:{operation}){{1,16}}", expression[len(call):]):
        raise ValueError("expected a helper call followed by wrapping arithmetic")
    operations = re.findall(operation, expression[len(call):])
    # Keep previous full single-add bundles byte-replayable.
    if len(operations) == 1 and operations[0][0] == "add":
        tail = Tail(LEAVES["operand"](operations[0][1]), False)
    else:
        suffix = "returned_value"
        for op, arg in operations:
            suffix = f"(then_{op} {suffix} {LEAVES['operand'](arg)})"
        tail = Tail(suffix, True)
    pure = prepare(inner.encode())
    term, = LEAVES["functions"](pure.decode()).values()
    if not re.fullmatch(r"[ab](?:\.wrapping_(?:add|sub|mul)\([ab0-9]+\))*", body):
        raise ValueError("expected a wrapping arithmetic helper")
    flattened = outer.strip().replace(helper + "(a, b)", body).encode()
    combined = prepare(flattened)
    driver = combined[len(flattened):]
    claims = [IMAGES["source_claim"](next(iter(IMAGES["contracts"](s.decode()).values()))[0])
              for s in (pure, combined)]
    if not all(c.startswith(("(same ", "(add", "(mul", "(sub")) for c in claims):
        raise ValueError("expected arithmetic claims")
    return helper, second[1], term, tail, claims, source + driver, pure


def assemble(caller, helper):
    pc, outer = caller
    target, inner = helper
    # Preserve the linked BL displacement, including alignment gaps.
    # The last word of the caller is an out-of-line stack guard branch.
    calls = [i for i, word in enumerate(outer) if word >> 26 == 0x25]
    ret = (0xF840849E, 0xD65F03C0)
    if (len(calls) != 1 or outer[-3:-1] != ret or inner[-2:] != ret or
            not len(outer) * 4 <= target - pc <= 512):
        raise ValueError("expected a forward call and two returning functions")
    i, = calls
    if pc + 4 * (i + (outer[i] & 0x3FFFFFF)) != target:
        raise ValueError("call does not reach the helper")
    gap = (target - pc) // 4 - len(outer)
    region = outer + (0xD4200000,) * gap + inner
    prefix = IMAGES["LOAD"] + (0xD2A0082F, 0x910041E4)  # x15 = buffer, x4 = x15 + 16
    base = IMAGES["ENTRY"] + 4 * (7 + len(prefix) + 3)
    resume = base + 4 * (len(region) + 1)
    prefix += (0xD280001E | ((resume & 65535) << 5), 0xF2A0081E, 0xF800009E)
    body = prefix + region + (0xD4200000,) + WRITE + DONE
    code = IMAGES["READ"] + (0xD1004000, 0xB5000000 | ((1 + len(body)) << 5)) + body + IMAGES["FAIL"]
    raw = IMAGES["header"](IMAGES["HEADER"] + 4 * len(code), capacity=24) + struct.pack(f"<{len(code)}I", *code)
    path = code[5:7] + prefix + outer[:i+1] + inner + outer[i+1:-1] + WRITE[:-1]
    # Describe the exact memory after the caller spills and pushes.
    frame = f"stored 8 (buffer + 16) {resume} response.bytes"
    if outer[3] in (0xF9000086, 0xF9000087):
        spill = "b" if outer[3] == 0xF9000086 else "a"
        frame = f"stored 8 (buffer + 8) {spill} ({frame})"
    frame = f"stored 8 buffer {base + 4 * (i + 1)} ({frame})"
    return raw, path, frame


def compact_parts(raw):
    # The nested prefix is 15 words. The trap, write and exits occupy
    # the last 17. Split the two functions at the BL's actual target.
    start = IMAGES["HEADER"] + 15 * 4
    length = len(raw) - start - 17 * 4
    if length % 4 or not 24 <= length <= 512:
        raise ValueError("invalid compact call extent")
    code = struct.unpack_from(f"<{length//4}I", raw, start)
    calls = [i for i, word in enumerate(code) if word >> 26 == 0x25]
    if len(calls) != 1:
        raise ValueError("expected a single BL in compact call")
    i, = calls
    split = i + (code[i] & 0x3FFFFFF)
    if (not 4 <= split <= 64 or not 2 <= len(code) - split <= 64
            or i >= split - 3 or code[split-1] != 0xD4200000):
        raise ValueError("invalid compact call boundary")
    pc = IMAGES["ENTRY"] + 15 * 4
    caller, callee = (pc, code[:split]), (pc + 4 * split, code[split:])
    rebuilt, path, frame = assemble(caller, callee)
    if raw != rebuilt:
        raise ValueError("unexpected compact call ELF layout")
    return callee, path, frame


def derive_compact(source, raw):
    helper, name, term, tail, (c1, c2), combined, _ = parse(source)
    callee, path, frame = compact_parts(raw)
    key = f"{CRATE}::{helper}".encode()
    leaf, _ = LEAVES["generate_at"](combined, raw, {key: term}, {key: callee})
    program = theorem(raw, path, frame, helper, name, term, tail, c1, c2, source)
    return {"function.rt": source, "program": raw,
            "Leaf.antt": leaf.encode(), "Program.antt": program.encode()}


def compare_pie(source, raw, linked):
    helper, name, *_ = parse(source)
    h, f = (f"{CRATE}::{n}".encode() for n in (helper, name))
    symbols = LEAVES["symbols"](linked, {h: 0, f: 0})
    # First validate the original displacement and both return sequences.
    assemble(symbols[f], symbols[h])
    pc, outer = symbols[f]
    _, inner = symbols[h]
    if outer[-1] >> 26 != 0x05:
        raise ValueError("expected out-of-line overflow branch")
    # B uses a signed displacement relative to the branch itself.
    delta = ((outer[-1] & 0x3FFFFFF) ^ 0x2000000) - 0x2000000
    if pc + 4 * (len(outer) - 1 + delta) != overflow_address(linked):
        raise ValueError("overflow branch does not reach the ARM64 handler")
    i, = [j for j, word in enumerate(outer) if word >> 26 == 0x25]
    # Only the BL displacement and unreachable overflow jump may differ.
    packed = outer[:i] + (0x94000000 | (len(outer) - i),) + outer[i+1:-1] + (0xD4200000,)
    expected, _, _ = assemble((pc, packed), (pc + 4 * len(outer), inner))
    if raw != expected:
        raise ValueError("native call image differs from the ordinary linked functions")


def derive(source, linked):
    helper, name, term, tail, (c1, c2), combined, pure = parse(source)
    h, f = (f"{CRATE}::{n}".encode() for n in (helper, name))
    symbols = LEAVES["symbols"](linked, {h: 0, f: 0})
    leaf, _ = LEAVES["generate"](CRATE, pure, linked)
    raw, path, frame = assemble(symbols[f], symbols[h])
    leaf = leaf.replace(sha256(pure).hexdigest(), sha256(combined).hexdigest())
    program = theorem(raw, path, frame, helper, name, term, tail, c1, c2, source)
    return {"function.rt": source, "program": raw, "linked.elf": linked,
            "Leaf.antt": leaf.encode(), "Program.antt": program.encode()}


def execution(raw, path, frame, term, tail, initial):
    code = [x for x, in struct.iter_unpack("<I", raw[IMAGES["HEADER"]:])]
    intro = f"""let file : List ℕ = [ {words(w for w, in struct.iter_unpack("<I", raw))} ] in
  let m = entry {initial} 0x400000 file in
  let call = trace [ {words(code[:4])} ] (at_pc m 0x4000E8) in
  let t = pending m call in
  let response = received t payload in
  let a = input payload 0 in
  let b = input payload 8 in
  let frame = record response {{ bytes = {frame} }} in
  let result = value a b {tail.expression(term)} in
  let out = invoke [ {words(path)} ] (returned t payload 16) in
  let u = pending response out in"""
    return intro, IMAGES["ENTRY"] + 4 * (len(code) - 11)


def trace_of(files, initial):
    helper, name, term, tail, *_ = parse(files["function.rt"])
    h, f = (f"{CRATE}::{n}".encode() for n in (helper, name))
    if "linked.elf" in files:
        symbols = LEAVES["symbols"](files["linked.elf"], {h: 0, f: 0})
        raw, path, frame = assemble(symbols[f], symbols[h])
    else:
        raw = files["program"]
        _, path, frame = compact_parts(raw)
    intro, pc = execution(raw, path, frame, term, tail, initial)
    return tail.expression(term), intro, pc


def theorem(raw, path, frame, helper, name, term, tail, c1, c2, source):
    code = [x for x, in struct.iter_unpack("<I", raw[IMAGES["HEADER"]:])]
    intro, pc = execution(raw, path, frame, term, tail, "s")
    imports = IMAGES["READ_IMPORTS"] + """from Arm64.Execute use stored
from Arm64.State use reg
from IntegerFlags.Call use invoke, pair
from IntegerFlags.Process use sized, buffer
from IntegerFlags.Write use output, written, decoded
from IntegerFlags.Source use holds, decimal, spelling, same, add2, sub2, mul2, add3, sub3, mul3
from std.Path use ap, ◌∙◌
"""
    form = "pair"
    extra = ""
    if tail.chained:
        form = "chained"
        imports += "from IntegerFlags.Call use chained, suffix, compose, returned_value, then_add, then_sub, then_mul\n"
        extra = " suffix compose"
    return LEAVES["with_literals"](imports, (term, tail.witness, c1, c2)) + f"""
pub nested : (s : Machine) (payload : Bytes) →
  {intro}
  ({form} [ {words(helper.encode())} ] [ {words(name.encode())} ] {c1} {c2} {term} {tail.witness} ≡ [ {words(source)} ])
  × (file ≡ sized 24 [ {words(code)} ])
  × (request m call)
  × (output frame out {pc} result)
  × (reg u.registers 4 ≡ buffer + 24)
  × (reg u.registers 15 ≡ buffer)
  × (load 8 buffer u.bytes ≡ result)
  × (exits u (trace [ {words(code[-10:-7])} ] (written u 8)) 0)
  × ((n : ℕ) → eqb (wrap n) 8 ≡ false →
       exits u (trace [ {words(code[-10:-8]+code[-6:-4])} ] (written u n)) 126)
  × ((n : ℕ) → eqb (wrap n) 16 ≡ false →
       exits response (trace [ {words(code[5:7]+code[-3:-1])} ] (returned t payload n)) 125)
  × (holds {c1} a b (value a b {term}))
  × (holds {c2} a b result)
  × ((candidate : ℕ) → holds {c2} a b candidate → candidate ≡ result)
unfolding Arm64.RicherRuns.load_bytes Arm64.RicherRuns.stored load stored extent value trace invoke decode decode_more decode_richer decimal spelling{extra}
nested s payload =
  {intro}
  let answer : output frame out {pc} result =
    (refl, refl, refl, refl, refl,
     ap (λ r. stored 8 buffer r frame.bytes)
       (grind_qf only (zero-bit_or a, zero-bit_or b, zero-bit_or (value a b {term}), zero-bit_or result)), refl) in
  let bound : wrap result ≡ result = omega in
  (refl, refl, (refl, refl, refl, refl, refl, refl), answer, refl, refl,
   decoded answer.5 ∙ bound,
   (refl, refl, refl, refl),
   λ n bad.
     let nz : eqb (wrap (wrap (wrap n + (2 ^ 64 - 1 - 8) + 1))) 0 ≡ false = grind_qf only (bad) in
     rw nz (refl, refl, refl, refl),
   λ n bad.
     let nz : eqb (wrap (wrap (wrap n + (2 ^ 64 - 1 - 16) + 1))) 0 ≡ false = grind_qf only (bad) in
     rw nz (refl, refl, refl, refl),
   grind_qf, grind_qf, λ candidate spec. grind_qf only (spec))
"""


def leaf_module(files):
    helper, _, term, *_ = parse(files["function.rt"])
    return checked_leaf(files, helper, term, lambda program: compact_parts(program)[0])


def machine_modules(files, prefix=""):
    _, intro, _ = trace_of(files, "s")
    return {prefix + "Leaf": leaf_module(files),
            prefix + "Program": program_module(files, intro, nested=True)}


def check(checker, files):
    LEAVES["check_modules"](checker, machine_modules(files))
    return sha256(files["program"]).hexdigest()


def read_bundle(source, bundle, *, compact=False):
    if compact:
        return derive_compact(source, compact_image(source, bundle))
    if bundle.is_symlink() or {p.name for p in bundle.iterdir()} != FILES:
        raise ValueError("unexpected bundle contents")
    for path in bundle.iterdir():
        if path.is_symlink() or not path.is_file():
            raise ValueError("expected regular files")
    files = derive(source, (bundle / "linked.elf").read_bytes())
    for name, data in files.items():
        if (bundle / name).read_bytes() != data:
            raise ValueError(f"{name} differs from regenerated bundle")
    return files


def verify(checker, source, bundle, *, compact=False):
    return check(checker, read_bundle(source, bundle, compact=compact))


def call_candidate(kit, path, candidate, source, name, helper):
    subprocess.run([kit / "compile-native.sh", "--word-call", name, helper, path, candidate], check=True)
    if candidate.is_symlink() or not candidate.is_file() or candidate.stat().st_mode & 0o111:
        raise ValueError("expected non-executable call image")
    return derive_compact(source, candidate.read_bytes())


def build(checker, kit, source, destination, *, prove_source=False, compact=False, check_pie=False):
    if check_pie and not compact:
        raise ValueError("PIE comparison requires a compact build")
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new output directory")
    helper, name, _, _, _, combined, _ = parse(source)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve()
        if prove_source:
            from host_id import compiler_id
            compiler = (kit / "rattle-host").resolve()
            before = compiler_id(compiler)
            checks = work / "checks"
            checks.mkdir()
            runpy.run_path(str(HERE / "prove-witness.py"))["prove"](
                compiler, HERE.parents[1] / "rattle", checks, "aarch64-linux", pure=source)
        path = work / f"{CRATE}.rt"
        path.write_bytes(combined)
        linked = work / "linked"
        if not compact or check_pie:
            subprocess.run([kit / "compile-native.sh", "--strict", path, linked], check=True)
        candidate = None
        if compact:
            candidate = work / "candidate"
            files = call_candidate(kit, path, candidate, source, name, helper)
            if check_pie:
                compare_pie(source, files["program"], linked.read_bytes())
        else:
            files = derive(source, linked.read_bytes())
        check(checker, files)
        if prove_source and compiler_id(compiler) != before:
            raise ValueError("compiler changed during proof")
        if compact:
            files = {key: files[key] for key in ("program", "function.rt")}
        return publish(files, destination, candidate)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "check"))
    parser.add_argument("source", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--checker", type=Path, default=HERE.parents[1] / "antt-linux")
    parser.add_argument("--kit", type=Path, default=Path("rattle-linux-cli"))
    parser.add_argument("--prove-source", action="store_true")
    parser.add_argument("--compact", action="store_true", help="use the Rattle-linked standalone ELF")
    parser.add_argument("--check-pie", action="store_true", help="also compare both ordinary linked functions")
    args = parser.parse_args()
    if args.check_pie and (args.command != "build" or not args.compact):
        parser.error("--check-pie requires build --compact")
    source = args.source.read_bytes()
    checker = args.checker.resolve()
    if args.command == "build":
        digest = build(checker, args.kit.resolve(), source, args.directory, prove_source=args.prove_source,
                       compact=args.compact, check_pie=args.check_pie)
    else:
        if args.prove_source:
            parser.error("--prove-source requires build")
        digest = verify(checker, source, args.directory, compact=args.compact)
    print(f"checked nested program SHA256 {digest}")
