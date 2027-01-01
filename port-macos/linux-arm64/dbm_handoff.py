# SPDX-License-Identifier: Apache-2.0
"""Connect an actual return-slot write to the live helper fetches."""
from dbm_callers import SITES
from native_elf import symbols

COUNT = 3 + 4 * len(SITES)
HEADER = """
pub isolate : (p slot x : ℕ) (mem : Bytes) →
    p + 4 ≤ slot → load 4 p (stored 8 slot x mem) ≡ load 4 p mem
unfolding stored load
isolate p slot x mem h = grind_qf only (h)

pub reload8 : (p x : ℕ) (mem : Bytes) →
    load 8 p (stored 8 p x mem) ≡ wrap64 x
unfolding stored load
reload8 p x mem = grind_qf

pub popped : (s : Machine) (fail : Bool) (final : Option Machine) →
    post s fail final →
    let u = unwrap final s in
    (final ≡ some u)
    × (u.registers.pc ≡ wrap64 (load 8 (reg s.registers 4) s.bytes))
    × (reg u.registers 4 ≡ wrap64 (reg s.registers 4 + 8))
    × (u.bytes ≡ s.bytes)
    × (reg u.registers 0 ≡ cond fail 0 1)
popped s fail none h = absurd h
popped s fail (some u) h = (refl, h.2, h.3, h.5, h.0)
"""


def compose(module, elf, target, words):
    module = module.replace("use Machine, execute, load", "use Machine, execute, load, stored, Bytes")
    module += HEADER
    image = "[ " + ", ".join(map(hex, words)) + " ]"
    for name, index, frame, failure in SITES:
        key = f"dbm_witness::{name}".encode()
        base, caller = symbols(elf, {key: None}, max_bytes=4096)[key]
        pc = base + index * 4
        code = "[ " + ", ".join(map(hex, caller[index-2:index+4])) + " ]"
        start = f"entry (entry s {target:#x} {image}) {pc-8:#x} {code}"
        limit = max(pc+16, target+4*len(words)) + 8
        module += f"""
pub launch_{name} : (s : Machine) → {limit} ≤ reg s.registers 4 →
    let start = {start} in
    let slot = reg s.registers 4 - 8 in
    let result = advance (advance (advance (some start))) in
    let t = unwrap result start in
    (result ≡ some t) × (t.registers.pc ≡ {target:#x})
    × (reg t.registers 4 ≡ slot)
    × (t.bytes ≡ stored 8 slot {pc+4:#x} start.bytes)
    × (load 8 slot t.bytes ≡ {pc+4:#x})
    × (reg t.registers 7 ≡ reg s.registers 7)
    × (reg t.registers 6 ≡ reg s.registers 6)
unfolding decode decode_more decode_richer extent load
launch_{name} s h =
    let start = {start} in
    let slot = reg s.registers 4 - 8 in
    let pos : wrap64 (reg s.registers 4 + 18446744073709551608) ≡ slot = omega h in
    let branch : load 4 {pc:#x} (stored 8 slot {pc+4:#x} start.bytes) ≡ {caller[index]:#x} =
        rw (isolate {pc:#x} slot {pc+4:#x} start.bytes (omega h)) refl in
    rw (pos, branch) (refl, refl, omega h, refl, reload8 slot {pc+4:#x} start.bytes, refl, refl)
"""
        fetches = []
        for i, word in enumerate(words):
            addr = f"(wrap64 (t.registers.pc + {4*i}))" if i else "t.registers.pc"
            fetches.append(f"""    let f{i} : load 4 {addr} t.bytes ≡ {word:#x} =
        rw (h.1, h.3, isolate {target+4*i:#x} slot {pc+4:#x} start.bytes (omega bound)) refl in""")
        args = " ".join(f"f{i}" for i in range(len(words)))
        context = f"""    let start = {start} in
    let slot = reg s.registers 4 - 8 in
    let t = unwrap (advance (advance (advance (some start)))) start in
    let a = reg t.registers 7 in
    let b = reg t.registers 6 in
    let same = same_bool (nonneg a) (nonneg b) in
    let stable = same_bool (nonneg (wrap64 (a + b))) (nonneg a) in
    let final = finish t same stable in
    let u = unwrap final t in"""
        module += f"""
pub handoff_{name} : (s : Machine) → {limit} ≤ reg s.registers 4 →
{context}
    outcome t same stable
    × (final ≡ some u)
    × (u.registers.pc ≡ {pc+4:#x})
    × (reg u.registers 4 ≡ wrap64 (reg s.registers 4))
    × (u.bytes ≡ stored 8 slot {pc+4:#x} start.bytes)
unfolding extent load
handoff_{name} s bound =
{context}
    let h = launch_{name} s bound in
{chr(10).join(fetches)}
    let ok = checked_add t {args} in
    let ret = popped t (same && not stable) final ok in
    (ok, ret.0, rw (ret.1, h.2, h.4) refl, rw (ret.2, h.2) (omega bound), rw (ret.3) h.3)
"""
        dest = base + failure*4
        loads = "\n".join(f"    load 4 {pc+4*i:#x} u.bytes ≡ {caller[index+i]:#x} →"
                          for i in range(1, 4))
        after = f"""    let result = advance (advance (advance (some u))) in
    let v = unwrap result u in
    (result ≡ some v)
    × (v.registers.pc ≡ cond failed {dest:#x} {pc+16:#x})
    × (reg v.registers 4 ≡ wrap64 (reg u.registers 4 + {frame}))
    × (reg v.registers 2 ≡ reg u.registers 2)
    × (reg v.registers 12 ≡ reg u.registers 12)
    × (v.bytes ≡ u.bytes)"""
        module += f"""
pub continue_{name} : (u : Machine) (failed : Bool) →
    u.registers.pc ≡ {pc+4:#x} →
{loads}
    reg u.registers 0 ≡ cond failed 0 1 →
{after}
unfolding decode decode_more decode_richer
continue_{name} u true hp x y z tag =
    rw (hp, x, y, z) (refl, grind_qf only (tag), omega, refl, refl, refl)
continue_{name} u false hp x y z tag =
    rw (hp, x, y, z) (refl, grind_qf only (tag), omega, refl, refl, refl)
"""
        resume = "\n".join(f"""    let r{i} : load 4 {pc+4*i:#x} u.bytes ≡ {caller[index+i]:#x} =
        rw (h.4, isolate {pc+4*i:#x} slot {pc+4:#x} start.bytes (omega bound)) refl in"""
                           for i in range(1, 4))
        module += f"""
pub through_{name} : (s : Machine) → {limit} ≤ reg s.registers 4 →
{context}
    let failed = same && not stable in
{after}
unfolding extent load
through_{name} s bound =
{context}
    let failed = same && not stable in
    let h = handoff_{name} s bound in
{resume}
    continue_{name} u failed h.2 r1 r2 r3 (popped t failed final h.0).4
"""
    return module
