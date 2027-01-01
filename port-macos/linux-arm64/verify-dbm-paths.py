#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check every control-flow path of the linked ARM64 checked_add_i64."""
import argparse
from hashlib import sha256
from pathlib import Path
import runpy

from native_elf import symbols

DBM = runpy.run_path(str(Path(__file__).with_name("verify-dbm-witness.py")))
ROUTES = ("mixed", "safe", "overflow")
COUNT = DBM["DECLS"] + 11 + len(ROUTES)
HEADER = """
-- Decode at the live PC. Only the ABI return pop may touch data.
abbrev guarded : Option Machine → Option Machine
guarded state = elim state [
  none ↦ none
  | some s ↦
    let word = load 4 s.registers.pc s.bytes in
    elim (decode word) [
      none ↦ none
      | some i ↦ cond (is_predictable i && permitted word (access_of i s.registers))
          (some (execute i s)) none
    ]
]

-- The same preserved register set as IntegerFlags.Translation.outcome.
abbrev preserved : Machine → Machine → Type 0
preserved s t =
    (t.registers.q ≡ s.registers.q)
    × (t.registers.x 3 ≡ s.registers.x 3)
    × (t.registers.x 5 ≡ s.registers.x 5)
    × (t.registers.x 12 ≡ s.registers.x 12)
    × (t.registers.x 13 ≡ s.registers.x 13)
    × (t.registers.x 14 ≡ s.registers.x 14)
    × (t.registers.x 15 ≡ s.registers.x 15)
    × (t.registers.x 28 ≡ s.registers.x 28)

abbrev signed_result : ℕ → ℕ → Bool → ℕ → Type 0
signed_result a b failed payload = elim failed [
    false ↦ bias payload + H64 ≡ bias a + bias b
    | true ↦ (c : ℕ) → c < W64 → bias c + H64 ≡ bias a + bias b → ⊥
]

no_signed_sum : (a b : ℕ) → a < W64 → b < W64 →
    overflows a b ≡ true → signed_result a b true 0
no_signed_sum a b ha hb ov c hc eq = grind_qf only (ha, hb, ov, hc, eq)

abbrev unwrap : Option Machine → Machine → Machine
unwrap state s = elim state [ none ↦ s | some t ↦ t ]
"""


def block_lemma(words, start, end):
    # Work from actual fetched words. Each load is relative to the PC at
    # block entry. AnTT must establish that execution reaches that address.
    pc = "s.registers.pc"
    state = "(some s)"
    names, premises = [], []
    for index in range(start, end):
        names.append(f"w{index}")
        premises.append(f"    load 4 {pc} s.bytes ≡ {words[index]:#x} →")
        pc = f"(wrap64 ({pc} + 4))"
        state = f"(guarded {state})"
    if start == 0:
        inputs = ""
        let = """    let a = reg s.registers 7 in
    let b = reg s.registers 6 in"""
        branch = "cond (same_bool (nonneg a) (nonneg b)) 52 40"
        payload = "wrap64 (a + b)"
        tag = "cond (nonneg a) 1 0"
        arguments = ""
        facts = "bit_and_self (reg s.registers 7), bit_and_self (reg s.registers 6)"
        preserve = "omega, grind_qf only (bit_and_self (reg s.registers 7))"
    else:
        inputs = " (a : Bool) → reg s.registers 0 ≡ cond a 1 0 →"
        let = "    let total = reg s.registers 2 in"
        branch = f"cond (same_bool (nonneg total) a) {(1 << 64) - 12} 24"
        payload = "total"
        tag = "cond a 1 0"
        arguments = "a saved "
        facts = "bit_and_self (reg s.registers 2), saved"
        preserve = "refl, saved"
    return f"""
pub emitted_block_{start} : (s : Machine) →{inputs}
{chr(10).join(premises)}
{let}
    let t = unwrap {state} s in
        ({state} ≡ some t)
        × (t.registers.pc ≡ wrap64 (s.registers.pc + {branch}))
        × (reg t.registers 2 ≡ {payload})
        × (reg t.registers 0 ≡ {tag})
        × (reg t.registers 4 ≡ reg s.registers 4)
        × (t.registers.sp ≡ s.registers.sp)
        × (t.bytes ≡ s.bytes)
        × preserved s t
unfolding decode decode_more decode_richer
emitted_block_{start} s {arguments}{" ".join(names)} =
  rw ({", ".join(names)})
    (refl, grind_qf only ({facts}), {preserve}, refl, refl, refl, (refl, refl, refl, refl, refl, refl, refl, refl))
"""


def steps(count, state):
    return "(guarded " * count + f"(some {state})" + ")" * count


def path_lemma(words, route):
    direct = route == "mixed"
    success = route != "overflow"
    start, stop = (10, 13) if success else (19, 23)
    indices = list(range(10)) + ([] if direct else list(range(13, 19))) + list(range(start, stop))
    names = [f"w{i}" for i in indices]
    def address(i):
        return f"(wrap64 (s.registers.pc + {4*i}))" if i else "s.registers.pc"
    loads = [f"    load 4 {address(i)} s.bytes ≡ {words[i]:#x} →" for i in indices]
    same = "false" if direct else "true"
    sign = "true" if success else "false"
    a = "(reg s.registers 7)"
    b = "(reg s.registers 6)"
    total = f"(wrap64 ({a} + {b}))"
    loads.append(f"    same_bool (nonneg {a}) (nonneg {b}) ≡ {same} →")
    names.append("signs")
    if not direct:
        loads.append(f"    same_bool (nonneg {total}) (nonneg {a}) ≡ {sign} →")
        names.append("result")
    proof = []
    def fetch(state, low, high, pc_fact, memory):
        pc = f"{state}.registers.pc"
        for i in range(low, high):
            if state == "s" and i < 2:
                proof.append(f"  let f{i} = w{i} in")
            else:
                proof.append(f"  let p{i} : {pc} ≡ {address(i)} = omega {pc_fact} in")
                facts = f"(p{i}, {memory})" if memory else f"p{i}"
                proof.append(f"  let f{i} : load 4 {pc} {state}.bytes ≡ {words[i]:#x} = rw {facts} w{i} in")
            pc = f"(wrap64 ({pc} + 4))"
        return " ".join(f"f{i}" for i in range(low, high))
    args = fetch("s", 0, 10, "", "")
    proof.append(f"  let t = unwrap {steps(10, 's')} s in")
    proof.append(f"  let h = emitted_block_0 s {args} in")
    proof.append(f"  let pc : t.registers.pc ≡ {address(10 if direct else 13)} = rw (h.1, signs) refl in")
    if direct:
        args = fetch("t", start, stop, "pc", "h.6")
        first, stack, memory, sp = "h.0", "h.4", "h.6", "h.5"
        value = "h.2"
    else:
        args = fetch("t", 13, 19, "pc", "h.6")
        proof.append(f"  let u = unwrap {steps(6, 't')} t in")
        proof.append(f"  let k = emitted_block_13 t (nonneg {a}) h.3 {args} in")
        proof.append(f"  let dest : u.registers.pc ≡ {address(start)} = rw (k.1, h.2, result) (omega pc) in")
        proof.append("  let mem : u.bytes ≡ s.bytes = rw (k.6, h.6) refl in")
        args = fetch("u", start, stop, "dest", "mem")
        first, stack, memory, sp = "h.0, k.0", "k.4, h.4", "mem", "rw (k.5, h.5) refl"
        value = "k.2, h.2"
    failed = "false" if success else "true"
    facts = "signs" if direct else "(signs, result)"
    proof.append(f"  let ov : overflows {a} {b} ≡ {failed} = rw {facts} refl in")
    law = "checked_add_bias_exact" if success else "no_signed_sum"
    proof.append(f"  let exact = {law} {a} {b} (omega) (omega) ov in")
    signed = f"rw ({value}) exact" if success else "exact"
    frame = "h.7" if direct else "(" + ", ".join(
        f"rw (k.7.{i}, h.7.{i}) refl" for i in range(8)) + ")"
    proof.append(f"  rw ({first})")
    proof.append(f"    (rw ({args.replace(' ', ', ')})")
    payload = f"rw ({value}) refl" if success else "refl"
    proof.append(f"      (refl, {payload}, rw ({stack}, {memory}) refl, omega ({stack}), {sp}, {memory}, {signed}, {frame}))")
    return f"""
pub path_{route} : (s : Machine) →
{chr(10).join(loads)}
    elim {steps(len(indices), 's')} [
      none ↦ (some s ≡ none)
      | some t ↦
        (reg t.registers 0 ≡ {int(success)})
        × (reg t.registers 2 ≡ {total if success else '0'})
        × (t.registers.pc ≡ wrap64 (load 8 (reg s.registers 4) s.bytes))
        × (reg t.registers 4 ≡ wrap64 (reg s.registers 4 + 8))
        × (t.registers.sp ≡ s.registers.sp)
        × (t.bytes ≡ s.bytes)
        × signed_result {a} {b} {failed} (reg t.registers 2)
        × preserved s t
    ]
unfolding decode decode_more decode_richer
path_{route} s {" ".join(names)} =
{chr(10).join(proof)}
"""


def all_paths(words, entry_pc):
    loads = []
    for i, word in enumerate(words):
        pc = f"(wrap64 (s.registers.pc + {4*i}))" if i else "s.registers.pc"
        loads.append(f"    load 4 {pc} s.bytes ≡ {word:#x} →")
    premises = "\n".join(loads)
    names = " ".join(f"w{i}" for i in range(23))

    def arguments(indices):
        return " ".join(f"w{i}" for i in indices)

    mixed = arguments(range(13))
    safe = arguments(list(range(10)) + list(range(13, 19)) + list(range(10, 13)))
    overflow = arguments(list(range(10)) + list(range(13, 23)))
    a, b = "(reg s.registers 7)", "(reg s.registers 6)"
    same = f"(same_bool (nonneg {a}) (nonneg {b}))"
    stable = f"(same_bool (nonneg (wrap64 ({a} + {b}))) (nonneg {a}))"
    image = ", ".join(f"{w:#x}" for w in words)
    return f"""
abbrev outcome : Machine → Bool → Bool → Type 0
outcome s same stable =
    let final = cond same (cond stable {steps(19, "s")} {steps(20, "s")}) {steps(13, "s")} in
    let overflowed = same && not stable in
    elim final [
      none ↦ (some s ≡ none)
      | some t ↦
        (reg t.registers 0 ≡ cond overflowed 0 1)
        × (reg t.registers 2 ≡ cond overflowed 0 (wrap64 ({a} + {b})))
        × (t.registers.pc ≡ wrap64 (load 8 (reg s.registers 4) s.bytes))
        × (reg t.registers 4 ≡ wrap64 (reg s.registers 4 + 8))
        × (t.registers.sp ≡ s.registers.sp)
        × (t.bytes ≡ s.bytes)
        × signed_result {a} {b} overflowed (reg t.registers 2)
        × preserved s t
    ]

by_signs : (s : Machine) (x y : Bool) →
{premises}
    {same} ≡ x → {stable} ≡ y → outcome s x y
by_signs s false false {names} h _ = path_mixed s {mixed} h
by_signs s false true {names} h _ = path_mixed s {mixed} h
by_signs s true true {names} h k = path_safe s {safe} h k
by_signs s true false {names} h k = path_overflow s {overflow} h k

pub checked_add : (s : Machine) →
{premises}
    outcome s {same} {stable}
checked_add s {names} =
    by_signs s {same} {stable} {names} refl refl

pub checked_image : (s : Machine) →
    let start = entry s {entry_pc:#x} [ {image} ] in
    outcome start {same} {stable}
unfolding extent load
checked_image s =
    checked_add (entry s {entry_pc:#x} [ {image} ]) {" ".join(["refl"] * len(words))}
"""


def proof(words, pc):
    # unwrap is only used with a proof that the entire block returned some.
    module = DBM["MODULE"].replace("use none, some", "use Option, none, some")
    module = module.replace("from IntegerFlags.Fetch use advance",
                            "from IntegerFlags.Linked use extent\n"
                            "from Arm64.Execute use is_predictable, access_of\nfrom IntegerFlags.Translation use entry, permitted\nfrom std.List use [], ◌∷◌")
    blocks = block_lemma(words, 0, 10) + block_lemma(words, 13, 19)
    paths = "".join(path_lemma(words, route) for route in ROUTES)
    return module + HEADER + blocks + paths + all_paths(words, pc)


def source_digest(source):
    digest = sha256(source).hexdigest()
    if digest != DBM["SOURCE_SHA"]:
        raise ValueError("unexpected dbm_witness.rt source")
    return digest


def verify(checker, elf, test):
    source = Path(__file__).with_name("dbm_witness.rt").read_bytes()
    digest = source_digest(source)
    elf_digest = sha256(elf).hexdigest()
    pc, words = symbols(elf, {DBM["SYMBOL"]: None})[DBM["SYMBOL"]]
    if len(words) != len(DBM["TEMPLATE"]):
        raise ValueError("unexpected checked_add_i64 extent")
    module = (f"-- dbm_witness.rt SHA256 {digest}\n-- ELF SHA256 {elf_digest}\n"
              + proof(words, pc))
    leaves = DBM["LEAVES"]
    leaves["check_module"](checker, module, COUNT)
    print(f"checked mixed, safe and overflow paths at {pc:#x}, ELF SHA256 {elf_digest}", flush=True)
    if test:
        try:
            source_digest(source.replace(b"Some(s)", b"Some(a)", 1))
        except ValueError:
            print("rejected changed source payload", flush=True)
        else:
            raise ValueError("accepted changed source payload")
        off_by_one = module.replace("bias payload + H64 ≡", "bias payload + H64 + 1 ≡")
        leaves["expect_rejection"](checker, off_by_one, COUNT, "path_mixed")
        print("rejected off-by-one signed result in path_mixed", flush=True)
        # A redundant LDR X0, [X4] would leave the returned value and
        # preserved registers intact, but it is an extra data access.
        extra_read = list(words)
        extra_read[2] = 0xF9400080
        leaves["expect_rejection"](checker, proof(extra_read, pc), COUNT, "emitted_block_0")
        print("rejected redundant data load", flush=True)
        # Redirect the redundant MOV X0, #0 to X3. The following CSET
        # overwrites X0, so this only violates register preservation.
        for index, mask, name in ((2, 3, "emitted_block_0"), (9, 32, "emitted_block_0"),
                                  (18, 32, "emitted_block_13"), (10, 32, "path_mixed"),
                                  (19, 32, "path_overflow")):
            changed = bytearray(elf)
            changed[pc + 4 * index] ^= mask
            _, bad = symbols(bytes(changed), {DBM["SYMBOL"]: None})[DBM["SYMBOL"]]
            leaves["expect_rejection"](checker, proof(bad, pc), COUNT, name)
            print(f"rejected mutation at word {index} in {name}", flush=True)
    return module


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", type=Path)
    parser.add_argument("--checker", type=Path, default=Path("antt-linux"))
    parser.add_argument("--emit", type=Path)
    parser.add_argument("--test", action="store_true")
    args = parser.parse_args()
    module = verify(args.checker.resolve(), args.elf.read_bytes(), args.test)
    if args.emit:
        args.emit.write_text(module)
