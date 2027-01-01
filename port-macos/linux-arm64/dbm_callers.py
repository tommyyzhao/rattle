# SPDX-License-Identifier: Apache-2.0
"""Generate ARM64 proof obligations for both callers in the reviewed DBM build."""
from native_elf import symbols

# Caller, call word index, stack frame size and overflow block index.
# The targets are independent of the branch immediates being checked.
SITES = (("replay_diff_witness", 48, 88, 98), ("replay_neg_cycle", 55, 72, 92))
COUNT = 1 + 4 * len(SITES)
HEADER = """-- SPDX-License-Identifier: Apache-2.0
from Arm64.Decode use decode, decode_more
from Arm64.Execute use Bytes, Machine, load, stored, wrap
from Arm64.Richer use decode_richer
from Arm64.State use reg
from IntegerFlags.Fetch use advance
from IntegerFlags.Linked use extent
from IntegerFlags.Translation use entry, run
from Prim.Native.Nat use ℕ, ◌+◌, ◌-◌, ◌≤◌
from std.List use [], ◌∷◌
from std.Option use some, none
from std.Path use refl, ◌≡◌

pub reload : (p x : ℕ) (bytes : Bytes) →
    load 8 p (stored 8 p x bytes) ≡ wrap x
unfolding stored load
reload p x bytes = grind_qf
"""


def generate(elf, target):
    module = HEADER
    sites = {}
    for name, index, frame, failure in SITES:
        key = f"dbm_witness::{name}".encode()
        base, words = symbols(elf, {key: None}, max_bytes=4096)[key]
        if failure >= len(words) or index + 4 >= len(words):
            raise ValueError(f"short caller {name}")
        pc = base + index * 4
        sites[name] = pc
        call = f"[ {words[index]:#x} ]"
        push = f"[ {words[index-2]:#x}, {words[index-1]:#x} ]"
        module += f"""
pub push_{name} : (s : Machine) → 8 ≤ reg s.registers 4 →
    let start = entry s {pc-8:#x} {push} in
    let slot = reg s.registers 4 - 8 in
    elim (advance (advance (some start))) [
      none ↦ ⊥
      | some t ↦ (t.registers.pc ≡ {pc:#x})
        × (reg t.registers 4 ≡ slot)
        × (reg t.registers 7 ≡ reg s.registers 7)
        × (reg t.registers 6 ≡ reg s.registers 6)
        × (t.bytes ≡ stored 8 slot {pc+4:#x} start.bytes)
        × (load 8 slot t.bytes ≡ {pc+4:#x})
    ]
unfolding decode decode_more decode_richer extent load
push_{name} s h =
    let start = entry s {pc-8:#x} {push} in
    let slot = reg s.registers 4 - 8 in
    let pos : wrap (reg s.registers 4 + 18446744073709551608) ≡ slot = omega h in
    (refl, omega h, refl, refl, rw (pos) refl, rw (pos) (reload slot {pc+4:#x} start.bytes))

pub call_{name} : (s : Machine) →
    let start = entry s {pc:#x} {call} in
    elim (run {pc:#x} {call} start) [
      none ↦ ⊥
      | some t ↦ (t.registers.pc ≡ {target:#x})
        × (reg t.registers 30 ≡ {pc+4:#x})
        × (reg t.registers 7 ≡ reg s.registers 7)
        × (reg t.registers 6 ≡ reg s.registers 6)
        × (reg t.registers 4 ≡ reg s.registers 4)
        × (t.bytes ≡ start.bytes)
    ]
unfolding decode decode_more decode_richer run extent load
call_{name} s = (refl, refl, refl, refl, refl, refl)
"""
        code = "[ " + ", ".join(hex(w) for w in words[index+1:index+4]) + " ]"
        for tag, dest in ((0, base + 4*failure), (1, pc + 16)):
            module += f"""
pub resume_{name}_{tag} : (s : Machine) → reg s.registers 0 ≡ {tag} →
    let start = entry s {pc+4:#x} {code} in
    elim (run {pc+4:#x} {code} start) [
      none ↦ ⊥
      | some t ↦ (t.registers.pc ≡ {dest:#x})
        × (reg t.registers 4 ≡ wrap (reg s.registers 4 + {frame}))
        × (reg t.registers 2 ≡ reg s.registers 2)
        × (reg t.registers 12 ≡ reg s.registers 12)
        × (t.bytes ≡ start.bytes)
    ]
unfolding decode decode_more decode_richer run extent load
resume_{name}_{tag} s h = (grind_qf only (h), omega, refl, refl, refl)
"""
    return module, sites
