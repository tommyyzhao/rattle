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

from verified import CRATE, FILES, HERE, IMAGES, LEAVES, prepare, publish
from write_image import WRITE, DONE, words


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
    call = rf"{helper}\(a, b\)\.wrapping_add\(({LEAVES['OPERAND']})\)"
    m = re.fullmatch(call, second[2].strip())
    if not m:
        raise ValueError("expected helper(a, b).wrapping_add(operand)")
    rhs = LEAVES["operand"](m[1])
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
    return helper, second[1], term, rhs, claims, source + driver, pure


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


def derive(source, linked):
    helper, name, term, rhs, (c1, c2), combined, pure = parse(source)
    h, f = (f"{CRATE}::{n}".encode() for n in (helper, name))
    symbols = LEAVES["symbols"](linked, {h: 0, f: 0})
    leaf, _ = LEAVES["generate"](CRATE, pure, linked)
    raw, path, frame = assemble(symbols[f], symbols[h])
    leaf = leaf.replace(sha256(pure).hexdigest(), sha256(combined).hexdigest())
    program = theorem(raw, path, frame, helper, name, term, rhs, c1, c2, source)
    return {"function.rt": source, "program": raw, "linked.elf": linked,
            "Leaf.antt": leaf.encode(), "Program.antt": program.encode()}


def execution(raw, path, frame, term, rhs, initial):
    code = [x for x, in struct.iter_unpack("<I", raw[IMAGES["HEADER"]:])]
    intro = f"""let file : List ℕ = [ {words(w for w, in struct.iter_unpack("<I", raw))} ] in
  let m = entry {initial} 0x400000 file in
  let call = trace [ {words(code[:4])} ] (at_pc m 0x4000E8) in
  let t = pending m call in
  let response = received t payload in
  let a = input payload 0 in
  let b = input payload 8 in
  let frame = record response {{ bytes = {frame} }} in
  let result = value a b (plus {term} {rhs}) in
  let out = invoke [ {words(path)} ] (returned t payload 16) in
  let u = pending response out in"""
    return intro, IMAGES["ENTRY"] + 4 * (len(code) - 11)


def trace_of(files, initial):
    helper, name, term, rhs, *_ = parse(files["function.rt"])
    h, f = (f"{CRATE}::{n}".encode() for n in (helper, name))
    symbols = LEAVES["symbols"](files["linked.elf"], {h: 0, f: 0})
    raw, path, frame = assemble(symbols[f], symbols[h])
    intro, pc = execution(raw, path, frame, term, rhs, initial)
    return f"(plus {term} {rhs})", intro, pc


def theorem(raw, path, frame, helper, name, term, rhs, c1, c2, source):
    code = [x for x, in struct.iter_unpack("<I", raw[IMAGES["HEADER"]:])]
    intro, pc = execution(raw, path, frame, term, rhs, "s")
    imports = IMAGES["READ_IMPORTS"] + """from Arm64.Execute use stored
from Arm64.State use reg
from IntegerFlags.Call use invoke, pair
from IntegerFlags.Process use sized, buffer
from IntegerFlags.Write use output, written, decoded
from IntegerFlags.Source use holds, decimal, spelling, same, add2, sub2, mul2, add3, sub3, mul3
from std.Path use ap, ◌∙◌
"""
    return LEAVES["with_literals"](imports, (term, rhs, c1, c2)) + f"""
pub nested : (s : Machine) (payload : Bytes) →
  {intro}
  (pair [ {words(helper.encode())} ] [ {words(name.encode())} ] {c1} {c2} {term} {rhs} ≡ [ {words(source)} ])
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
unfolding Arm64.RicherRuns.load_bytes Arm64.RicherRuns.stored load stored extent value trace invoke decode decode_more decode_richer decimal spelling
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


def check(checker, files):
    LEAVES["check_modules"](checker, {"Leaf": (files["Leaf.antt"].decode(), 2),
                                     "Program": (files["Program.antt"].decode(), 1)})
    return sha256(files["program"]).hexdigest()


def read_bundle(source, bundle):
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


def verify(checker, source, bundle):
    return check(checker, read_bundle(source, bundle))


def build(checker, kit, source, destination, *, prove_source=False):
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new output directory")
    combined = parse(source)[5]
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
        subprocess.run([kit / "compile-native.sh", "--strict", path, linked], check=True)
        files = derive(source, linked.read_bytes())
        check(checker, files)
        if prove_source and compiler_id(compiler) != before:
            raise ValueError("compiler changed during proof")
        return publish(files, destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "check"))
    parser.add_argument("source", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--checker", type=Path, default=HERE.parents[1] / "antt-linux")
    parser.add_argument("--kit", type=Path, default=Path("rattle-linux-cli"))
    parser.add_argument("--prove-source", action="store_true")
    args = parser.parse_args()
    source = args.source.read_bytes()
    checker = args.checker.resolve()
    if args.command == "build":
        digest = build(checker, args.kit.resolve(), source, args.directory, prove_source=args.prove_source)
    else:
        if args.prove_source:
            parser.error("--prove-source requires build")
        digest = verify(checker, source, args.directory)
    print(f"checked nested program SHA256 {digest}")
