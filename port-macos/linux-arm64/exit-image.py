#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Turn an optimized leaf into a checked single-read Linux executable."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import runpy
import struct
import tempfile

V = runpy.run_path(str(Path(__file__).with_name("validate-leaves.py")))
BASE = 0x400000
HEADER = 64 + 3 * 56
ENTRY = BASE + HEADER
SVC = 0xD4000001
# read(0, 0x410000, 16), using a zero-filled, non-executable data segment.
READ = (0xD2800000, 0xD2A00821, 0xD2800202, 0xD28007E8, SVC)
# Reload the buffer address and both u64 inputs after the kernel returns.
LOAD = (0xD2A00821, 0xF8400027, 0xF8408026)
EXIT = (0xD2800BA8, SVC)
FAIL = (0xD2800FA0, *EXIT)  # exit(125)


def header(length, capacity=16):
    ident = b"\x7fELF\x02\x01\x01" + bytes(9)
    elf = struct.pack("<16sHHIQQQIHHHHHH", ident, 2, 183, 1, ENTRY, 64, 0, 0, 64, 56, 3, 0, 0, 0)

    def segment(kind, flags, addr, size, mem, align):
        return struct.pack("<IIQQQQQQ", kind, flags, 0, addr, addr, size, mem, align)

    return (elf + segment(1, 5, BASE, length, length, 65536)
            + segment(1, 6, 0x410000, 0, capacity, 65536) + segment(0x6474E551, 6, 0, 0, 0, 16))


def image(words, stdout=False, call_leaf=False):
    if words[-2:] != (0xF840849E, 0xD65F03C0):
        raise ValueError("expected a virtual stack pop and RET")
    tail = EXIT
    if stdout:
        from write_image import WRITE, DONE
        tail = WRITE + DONE
    body = LOAD + words[:-2] + tail
    if call_leaf:
        from write_image import invoke
        body = LOAD + invoke(words, ENTRY + 4 * (len(READ) + 2 + len(LOAD))) + tail
    # sub x0,x0,#16 and cbnz x0,fail. Displacement is measured from CBNZ.
    code = READ + (0xD1004000, 0xB5000000 | ((1 + len(body)) << 5)) + body + FAIL
    return header(HEADER + 4 * len(code)) + struct.pack(f"<{len(code)}I", *code)


IMPORTS = """-- SPDX-License-Identifier: Apache-2.0
from Arm64.Decode use decode, decode_more
from Arm64.Execute use Machine, load, wrap
from Arm64.Richer use decode_richer
from IntegerFlags.Linked use extent
from IntegerFlags.Process use executable, trace, at_pc, resumed, request, exits, answer, arg
from IntegerFlags.Translation use entry, value, first, second, plus, minus, times, choose
from native.Bits use zero-bit_or
from native.Bool use eqb
from Prim.Native.Nat use ℕ, ◌+◌, ◌-◌, ◌%◌, ◌^◌
from std.Bool use false
from std.List use List, [], ◌∷◌
from std.Path use refl, ◌≡◌
"""


CONTRACT_IMPORTS = IMPORTS.replace("◌^◌", "◌^◌, ◌*◌, ◌≤◌")


READ_IMPORTS = CONTRACT_IMPORTS + """from Arm64.Execute use Bytes
from IntegerFlags.Read use input, pending, received, returned
"""


def contracts(source):
    # Only carry a small, closed grammar into the theorem. Consume the
    # same declaration prefix as the expression parser, in the same order.
    remaining = re.sub(r"\A(?://[^\n]*\n)*", "", source).lstrip()
    conditions = {}
    for name in V["functions"](source):
        decl = V["FUNCTION"].match(remaining)
        if not decl or decl[1] != name:
            raise ValueError("function and contract disagree")
        clauses = re.findall(r"ensures\s+[a-z]+\s*\{([^{}]*)\}", decl[0])
        normalized = tuple(" ".join(c.split()) for c in clauses)
        arg = V["OPERAND"]
        binary = rf"[+*] {arg}(?: \+ {arg})?"
        subtract = rf"(?:[+] {arg} )?[+] 2 \^ 64 - {arg}"
        if len(normalized) == 1 and re.fullmatch(
                rf"result ≡ (?:[ab]|\([ab] (?:{binary}|{subtract})\) % 2 \^ 64)",
                normalized[0]):
            for token in re.findall(r"[0-9]+", normalized[0]):
                V["operand"](token)
            conditions[name] = (normalized[0], "grind_qf")
        elif len(normalized) == 1 and re.fullmatch(r"result ≡ bit_(and|or|xor) a b", normalized[0]):
            conditions[name] = (normalized[0], "grind_qf")
        elif normalized in (("a ≤ b → result ≡ a", "b ≤ a → result ≡ b"),
                            ("b ≤ a → result ≡ a", "a ≤ b → result ≡ b")):
            conditions[name] = (f"({normalized[0]}) × ({normalized[1]})", "(grind_qf, grind_qf)")
        else:
            raise ValueError(f"{name}: expected a supported arithmetic postcondition")
        remaining = remaining[decl.end():].lstrip()
    return conditions


def proof(label, elf, expr, contract=None, compose=False):
    if elf[:HEADER] != header(len(elf)) or not HEADER + 4 * 15 <= len(elf) <= HEADER + 4 * 96:
        raise ValueError("unexpected load layout or size")
    code = [w for (w,) in struct.iter_unpack("<I", elf[HEADER:])]
    if any(code[i] != SVC for i in (4, -4, -1)):
        raise ValueError("missing syscall boundary")
    result = f"\n-- {label} ELF SHA256 {sha256(elf).hexdigest()}\n"
    # Separate traces start at the ELF entry and at Linux's post-SVC PC.
    # Each proof uses fetched words from the actual executable, even on error.
    goals, proofs = [], []
    for kind, steps in (("start", range(5)), ("complete", range(5, len(code)-3)),
                        ("short", [5, 6, *range(len(code)-3, len(code))])):
        words = ", ".join(f"0x{code[i]:08X}" for i in steps[:-1])
        name = f"{kind}_{label}"
        arguments = "(s : Machine)"
        binders = ["s"]
        premises = []
        rules = []
        if kind == "short":
            arguments += " (n : ℕ)"
            binders += ["n", "bad"]
            premises.append("eqb (wrap n) 16 ≡ false")
        for i in steps:
            premises.append(f"load 4 0x{ENTRY+4*i:X} s.bytes ≡ 0x{code[i]:08X}")
            binders.append(f"w{i}")
            rules.append(f"w{i}")
        if kind == "start":
            goal = f"request s (trace [ {words} ] (at_pc s 0x4000E8))"
            body = "(refl, refl, refl, refl, refl, refl)"
        elif kind == "complete":
            goal = f"exits s (trace [ {words} ] (resumed s 0x4000FC 16)) (answer s {expr})"
            body = f"""let a = arg s 0 in
    let b = arg s 8 in
    (refl, grind_qf only (zero-bit_or a, zero-bit_or b, zero-bit_or (value a b {expr})), refl, refl)"""
        else:
            goal = f"exits s (trace [ {words} ] (resumed s 0x4000FC n)) 125"
            rules.insert(2, "nonzero")
            body = "(refl, refl, refl, refl)"
        lemma = ""
        if kind == "short":
            lemma = "let nonzero : eqb (wrap (wrap (wrap n + (2 ^ 64 - 1 - 16) + 1))) 0 ≡ false = grind_qf only (bad) in\n  "
        instantiated = goal.replace(" s ", " m ").replace("answer m ", "answer s ")
        # Only the file mapping changes. Both inputs lie outside it.
        if kind == "short":
            goals.append("((n : ℕ) → eqb (wrap n) 16 ≡ false → " + instantiated + ")")
            proofs.append(f"λ n bad. {name} m n bad" + " refl" * len(steps))
        else:
            goals.append("(" + instantiated + ")")
            proofs.append(f"{name} m" + " refl" * len(steps))
        assumptions = " →\n    ".join(premises)
        result += f"""
pub {name} : {arguments} →
    {assumptions} →
    {goal}
unfolding trace value decode decode_more decode_richer
{name} {' '.join(binders)} =
  {lemma}rw ({', '.join(rules)})
    {body}
"""
    if contract is not None:
        predicate, reason = contract
        goals.append(f"(let a = arg s 0 in let b = arg s 8 in let result = answer s {expr} in {predicate})")
        proofs.append(reason)
    raw = ", ".join(f"0x{word:08X}" for (word,) in struct.iter_unpack("<I", elf))
    text = ", ".join(f"0x{word:08X}" for word in code)
    claim = "\n    × ".join(goals)
    evidence = ",\n    ".join(proofs)
    result += f"""
pub file_{label} : (s : Machine) →
    let file : List ℕ = [ {raw} ] in
    let m = entry s 0x400000 file in
    (file ≡ executable [ {text} ])
    × {claim}
unfolding load extent{' value' if contract else ''}
file_{label} s =
  let m = entry s 0x400000 [ {raw} ] in
  (refl,
    {evidence})
"""
    if compose:
        # Give the actual SVC state to the read model. It obtains the address,
        # size and continuation PC from that state. The fallback
        # in pending is unreachable because request excludes a failed trace.
        before = ", ".join(f"0x{w:08X}" for w in code[:4])
        after = ", ".join(f"0x{w:08X}" for w in code[5:-4])
        short = ", ".join(f"0x{w:08X}" for w in (code[5], code[6], *code[-3:-1]))
        predicate, reason = contract
        intro = f"""let m = entry s 0x400000 [ {raw} ] in
  let call = trace [ {before} ] (at_pc m 0x4000E8) in
  let t = pending m call in
  let response = received t payload in
  let a = input payload 0 in
  let b = input payload 8 in
  let result = value a b {expr} in"""
        result += f"""
pub process_{label} : (s : Machine) (payload : Bytes) →
  {intro}
  (request m call)
  × (exits response (trace [ {after} ] (returned t payload 16)) result)
  × ((n : ℕ) → eqb (wrap n) 16 ≡ false →
       exits response (trace [ {short} ] (returned t payload n)) 125)
  × ({predicate})
unfolding load extent value trace decode decode_more decode_richer
process_{label} s payload =
  {intro}
  (start_{label} m refl refl refl refl refl,
   complete_{label} response{" refl" * (len(code)-8)},
   λ n bad. short_{label} response n bad refl refl refl refl refl,
   {reason})
"""
    return result


def source_claim(predicate):
    # contracts() has already consumed the entire postcondition. AnTT
    # renders the selected constructor and checks its type independently.
    if " × " in predicate:
        return "smaller" if predicate.startswith("(a ≤ b") else "larger"
    rhs = predicate.removeprefix("result ≡ ")
    if rhs.startswith("bit_"):
        return rhs.split()[0][4:] + "_result"
    if rhs in V["ARGS"]:
        return f"(same {V['operand'](rhs)})"
    tokens = rhs.removeprefix("(").removesuffix(") % 2 ^ 64").replace("+ 2 ^ 64 -", "-").split()
    op = "sub" if "-" in tokens else "mul" if "*" in tokens else "add"
    args = [V["operand"](arg) for arg in tokens[::2]]
    return f"({op}{len(args)} {' '.join(args)})"


def standalone_leaf(program):
    # The program contains 14 instructions before the function and
    # 17 words after it. Check every header and wrapper byte independently.
    start = HEADER + 14 * 4
    size = len(program) - start - 17 * 4
    if size % 4 or not 8 <= size <= 256:
        raise ValueError("invalid standalone function length")
    code = struct.unpack_from(f"<{size//4}I", program, start)
    if image(code, stdout=True, call_leaf=True) != program:
        raise ValueError("unexpected standalone ELF layout")
    return BASE + start, code


def generate(stem, raw, program, postconditions=False, compose=False, stdout=False, call_leaf=False,
             unique=False, source=None, exact_functions=False, standalone=False):
    call_leaf = call_leaf or unique
    stdout = stdout or call_leaf
    terms = V["functions"](raw.decode())
    claims = contracts(raw.decode()) if postconditions or compose or stdout else {}
    wanted = {f"{stem}::{key}".encode(): key for key in terms}
    if standalone:
        if not unique or source is None or len(wanted) != 1:
            raise ValueError("standalone validation requires one exact source")
        key, = wanted
        symbols = {key: standalone_leaf(program)}
    else:
        symbols = V["symbols"](program, wanted)
    imports = READ_IMPORTS if compose else CONTRACT_IMPORTS if postconditions else IMPORTS
    if stdout:
        import write_image
        imports = READ_IMPORTS + write_image.IMPORTS
        if call_leaf:
            imports += write_image.CALL_IMPORTS
    bindings = {}
    if source is not None or exact_functions:
        if not unique or (source is not None and (exact_functions or len(terms) != 1)):
            raise ValueError("expected unique source declarations")
        form = "definition" if exact_functions else "declaration"
        imports += (f"from IntegerFlags.Source use {form}, holds, decimal, spelling, "
                    "same, add2, sub2, mul2, add3, sub3, mul3, smaller, larger\n")
        remaining = re.sub(r"\A(?://[^\n]*\n)*", "", raw.decode()).lstrip()
        for name in terms:
            decl = V["FUNCTION"].match(remaining)
            if not decl or decl[1] != name or not remaining[decl.end():].startswith("\n"):
                raise ValueError(f"{name}: expected a complete declaration followed by LF")
            definition = remaining[:decl.end()+1].encode() if exact_functions else source
            bindings[name] = (definition, source_claim(claims[name][0]), form)
            remaining = remaining[decl.end()+1:].lstrip()
    expressions = list(terms.values()) + [item[1] for item in bindings.values()]
    if any(expr in ("and_ab", "or_ab", "xor_ab") for expr in terms.values()):
        imports = imports.replace("smaller, larger", "smaller, larger, and_result, or_result, xor_result")
    module = V["with_literals"](imports, expressions) + f"\n-- Source SHA256 {sha256(raw).hexdigest()}\n-- Linked SHA256 {sha256(program).hexdigest()}\n"
    images = {}
    for key, label in wanted.items():
        data = image(symbols[key][1], stdout, call_leaf)
        images[label] = data
        if stdout:
            module += write_image.proof(label, data, terms[label], claims[label], HEADER, ENTRY,
                                        call_leaf, unique, bindings.get(label))
        else:
            module += proof(label, data, terms[label], claims.get(label), compose)
    per_function = 1 if stdout else 5 if compose else 4
    return images, module, per_function * len(terms)


def match_images(dest, images, module):
    if {path.name for path in dest.iterdir()} != set(images) | {"Validated.antt"}:
        raise ValueError("unexpected executable or proof set")
    for label, expected in images.items():
        if (dest / label).read_bytes() != expected:
            raise ValueError(f"{label}: does not match linked instructions and adapter")
    if (dest / "Validated.antt").read_bytes() != module.encode():
        raise ValueError("saved proof differs from regenerated proof")


def build(checker, source, linked, dest, replay=False, postconditions=False, compose=False, stdout=False, call_leaf=False, unique=False):
    if not replay and (dest.exists() or dest.is_symlink()):
        raise ValueError("choose a fresh output directory")
    stdout = stdout or call_leaf or unique
    images, module, count = generate(source.stem, source.read_bytes(), linked.read_bytes(), postconditions,
                                     compose, stdout, call_leaf, unique)
    if replay:
        match_images(dest, images, module)
        V["check_module"](checker, module, count)
    else:
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            folder = Path(tmp) / "images"
            folder.mkdir()
            for label, data in images.items():
                path = folder / label
                path.write_bytes(data)
                path.chmod(0o755)
            (folder / "Validated.antt").write_bytes(module.encode())
            match_images(folder, images, module)
            V["check_module"](checker, module, count)
            folder.rename(dest)
    if stdout:
        detail = " with unique contract results" if unique else ""
        print(f"{source.name}: proved {len(images)} full-width outputs and all three exits{detail}")
        return
    detail = " including source postconditions" if postconditions else ""
    if compose:
        detail = " with the modeled read response and source postconditions"
    print(f"{source.name}: checked {len(images)} executables from entry through read and both exits{detail}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checker", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("linked", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--contracts", action="store_true", help="also prove the source postconditions on exit")
    parser.add_argument("--compose", action="store_true", help="connect both traces through a modeled read")
    parser.add_argument("--stdout", action="store_true", help="write all eight result bytes and check the write")
    parser.add_argument("--call", action="store_true", help="execute the entire linked leaf including its return")
    parser.add_argument("--unique", action="store_true", help="also prove that the contract fixes the entire output")
    args = parser.parse_args()
    build(args.checker.resolve(), args.source, args.linked, args.destination, args.replay, args.contracts, args.compose, args.stdout, args.call, args.unique)
