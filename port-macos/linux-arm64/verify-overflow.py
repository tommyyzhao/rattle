#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prove the linked Linux ARM64 _overflow handler basic blocks in AnTT."""
import argparse
from hashlib import sha256
from pathlib import Path
import struct

from native_elf import symbols
from verified import LEAVES

MAIN_MSG = b"thread 'main' has overflowed its stack\nfatal runtime error: stack overflow\n"
OTHER_MSG = b"thread '<unknown>' has overflowed its stack\nfatal runtime error: stack overflow\n"
CANDIDATES = (4, 0, 1, 2, 10)

HEADER = """-- SPDX-License-Identifier: Apache-2.0
from Arm64.Decode use decode, decode_more
from Arm64.Execute use Machine, access_of, execute, is_predictable, load, total, invert, wrap
from Arm64.State use reg
from Prim.Native.Nat use ℕ, ◌+◌, ◌^◌, ◌-◌, ◌/◌
from native.Bool use eqb
from std.Bool use true, false
from std.Option use none, some
from std.Path use refl, ◌≡◌

-- One 4-instruction unsigned range test for 1 <= (x15 - xr) mod 2^64 <= 2^40.
abbrev shifted_of : Machine → ℕ → ℕ
shifted_of s r =
  let diff = wrap (wrap (total (reg s.registers 15) (invert (reg s.registers r)) 1)) in
  wrap (wrap (wrap (total diff (invert 1) 1)) / 2 ^ 40)

abbrev range_check : Machine → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → Type 0
range_check s r trap_off a b c d =
  let shifted = shifted_of s r in
  elim (decode a) [
    none ↦ (some s ≡ none)
    | some i ↦
      let t = execute i s in
      elim (decode b) [
        none ↦ (some t ≡ none)
        | some j ↦
          let u = execute j t in
          elim (decode c) [
            none ↦ (some u ≡ none)
            | some k ↦
              let v = execute k u in
              elim (decode d) [
                none ↦ (some v ≡ none)
                | some l ↦
                  let w = execute l v in
                  (is_predictable i ≡ true) × (is_predictable j ≡ true)
                  × (is_predictable k ≡ true) × (is_predictable l ≡ true)
                  × (access_of i s.registers ≡ none) × (access_of j t.registers ≡ none)
                  × (access_of k u.registers ≡ none) × (access_of l v.registers ≡ none)
                  × (t.registers.pc ≡ wrap (s.registers.pc + 4)) × (t.bytes ≡ s.bytes)
                  × (u.registers.pc ≡ wrap (s.registers.pc + 8)) × (u.bytes ≡ s.bytes)
                  × (v.registers.pc ≡ wrap (s.registers.pc + 12)) × (v.bytes ≡ s.bytes)
                  × (w.bytes ≡ s.bytes) × (w.registers.sp ≡ s.registers.sp)
                  × (reg w.registers 0 ≡ reg s.registers 0)
                  × (reg w.registers 1 ≡ reg s.registers 1)
                  × (reg w.registers 2 ≡ reg s.registers 2)
                  × (reg w.registers 10 ≡ reg s.registers 10)
                  × (reg w.registers 14 ≡ reg s.registers 14)
                  × (reg w.registers 15 ≡ reg s.registers 15)
                  × (shifted ≡ 0 → w.registers.pc ≡ wrap (s.registers.pc + trap_off))
                  × (eqb shifted 0 ≡ false → w.registers.pc ≡ wrap (s.registers.pc + 16))
              ]
          ]
      ]
  ]

abbrev main_branch : Machine → ℕ → ℕ → ℕ → ℕ → Type 0
main_branch s a b c d =
  elim (decode a) [
    none ↦ (some s ≡ none)
    | some i ↦
      let t = execute i s in
      elim (decode b) [
        none ↦ (some t ≡ none)
        | some j ↦
          let u = execute j t in
          elim (decode c) [
            none ↦ (some u ≡ none)
            | some k ↦
              let v = execute k u in
              elim (decode d) [
                none ↦ (some v ≡ none)
                | some l ↦
                  let w = execute l v in
                  (is_predictable i ≡ true) × (is_predictable j ≡ true)
                  × (is_predictable k ≡ true) × (is_predictable l ≡ true)
                  × (access_of i s.registers ≡ none) × (access_of j t.registers ≡ none)
                  × (access_of k u.registers ≡ none) × (access_of l v.registers ≡ none)
                  × (t.registers.pc ≡ wrap (s.registers.pc + 4))
                  × (u.registers.pc ≡ wrap (s.registers.pc + 8))
                  × (v.registers.pc ≡ wrap (s.registers.pc + 12))
                  × (w.registers.pc ≡ wrap (s.registers.pc + 24))
                  × (w.bytes ≡ s.bytes) × (w.registers.sp ≡ s.registers.sp)
                  × (reg w.registers 1 ≡ wrap (s.registers.pc + 40))
                  × (reg w.registers 2 ≡ 75)
              ]
          ]
      ]
  ]

abbrev other_branch : Machine → ℕ → ℕ → ℕ → Type 0
other_branch s a b c =
  elim (decode a) [
    none ↦ (some s ≡ none)
    | some i ↦
      let t = execute i s in
      elim (decode b) [
        none ↦ (some t ≡ none)
        | some j ↦
          let u = execute j t in
          elim (decode c) [
            none ↦ (some u ≡ none)
            | some k ↦
              let v = execute k u in
              (is_predictable i ≡ true) × (is_predictable j ≡ true)
              × (is_predictable k ≡ true)
              × (access_of i s.registers ≡ none) × (access_of j t.registers ≡ none)
              × (access_of k u.registers ≡ none)
              × (t.registers.pc ≡ wrap (s.registers.pc + 16))
              × (u.registers.pc ≡ wrap (s.registers.pc + 20))
              × (v.registers.pc ≡ wrap (s.registers.pc + 24))
              × (v.bytes ≡ s.bytes) × (v.registers.sp ≡ s.registers.sp)
              × (reg v.registers 1 ≡ wrap (s.registers.pc + 115))
              × (reg v.registers 2 ≡ 80)
          ]
      ]
  ]

abbrev write_then_trap : Machine → ℕ → ℕ → ℕ → ℕ → Type 0
write_then_trap s a b svc back =
  elim (decode a) [
    none ↦ (some s ≡ none)
    | some i ↦
      let t = execute i s in
      elim (decode b) [
        none ↦ (some t ≡ none)
        | some j ↦
          let u = execute j t in
          (is_predictable i ≡ true) × (is_predictable j ≡ true)
          × (access_of i s.registers ≡ none) × (access_of j t.registers ≡ none)
          × (t.registers.pc ≡ wrap (s.registers.pc + 4))
          × (u.registers.pc ≡ wrap (s.registers.pc + 8))
          × (u.bytes ≡ s.bytes) × (u.registers.sp ≡ s.registers.sp)
          × (reg u.registers 0 ≡ 2)
          × (reg u.registers 1 ≡ reg s.registers 1)
          × (reg u.registers 2 ≡ reg s.registers 2)
          × (reg u.registers 8 ≡ 64)
          × (svc ≡ 0xD4000001)
          × (back ≡ 0x17FFFFF5)
      ]
  ]

abbrev back_to_trap : Machine → ℕ → Type 0
back_to_trap s w =
  elim (decode w) [
    none ↦ (some s ≡ none)
    | some i ↦
      let t = execute i s in
      (is_predictable i ≡ true) × (access_of i s.registers ≡ none)
      × (t.bytes ≡ s.bytes) × (t.registers.sp ≡ s.registers.sp)
      × (t.registers.pc ≡ wrap (s.registers.pc + (2 ^ 64 - 44)))
      × (load 4 t.registers.pc t.bytes ≡ 0xD4200020)
      × (load 4 (wrap (t.registers.pc + 4)) t.bytes ≡ 0x00000000)
  ]
"""


def words_of(elf, body):
    pc, words = body
    raw = struct.pack(f"<{len(words)}I", *words)
    if len(raw) != 284:
        raise ValueError(f"expected 284-byte _overflow symbol, got {len(raw)}")
    if raw[0x80:0xCB] != MAIN_MSG:
        raise ValueError("unexpected main stack-overflow diagnostic bytes")
    if raw[0xCB:0x11B] != OTHER_MSG:
        raise ValueError("unexpected thread stack-overflow diagnostic bytes")
    if raw[0x11B:] != b"\x00":
        raise ValueError("expected single zero padding byte after diagnostic strings")
    return pc, words[:32]


def generate(elf):
    entry = symbols(elf, {b"_overflow": None}, max_bytes=512)[b"_overflow"]
    entry_pc, code = words_of(elf, entry)
    proof = HEADER + f"""
-- Linked file/virtual address of the `_overflow` symbol in this ELF image.
abbrev OVERFLOW_ENTRY : ℕ
OVERFLOW_ENTRY = 0x{entry_pc:X}
"""
    count = 1
    for idx, reg in enumerate(CANDIDATES):
        off = idx * 4
        a, b, c, d = code[off:off + 4]
        trap_off = 0x58 - off * 4
        proof += f"""
pub check_x{reg} : (s : Machine) →
    load 4 s.registers.pc s.bytes ≡ 0x{a:08X} →
    load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x{b:08X} →
    load 4 (wrap (s.registers.pc + 8)) s.bytes ≡ 0x{c:08X} →
    load 4 (wrap (s.registers.pc + 12)) s.bytes ≡ 0x{d:08X} →
    range_check s {reg} {trap_off}
      (load 4 s.registers.pc s.bytes)
      (load 4 (wrap (s.registers.pc + 4)) s.bytes)
      (load 4 (wrap (s.registers.pc + 8)) s.bytes)
      (load 4 (wrap (s.registers.pc + 12)) s.bytes)
unfolding decode decode_more
check_x{reg} s ha hb hc hd = rw (ha, hb, hc, hd)
  (refl, refl, refl, refl, refl, refl, refl, refl,
   omega, refl, omega, refl, omega, refl, refl, refl, refl, refl, refl, refl, refl, refl,
   λ hit. rw (hit) omega, λ miss. rw (miss) omega)
"""
        count += 1

    # .Ltrap at index 20..21 (0x50..0x54)
    proof += f"""
pub trap_words : (s : Machine) →
    load 4 s.registers.pc s.bytes ≡ 0x{code[20]:08X} →
    load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x{code[21]:08X} →
    (load 4 s.registers.pc s.bytes ≡ 0xD4200020)
    × (load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x00000000)
trap_words s ha hb = (ha, hb)

pub select_main : (s : Machine) →
    reg s.registers 14 ≡ 0 →
    load 4 s.registers.pc s.bytes ≡ 0x{code[22]:08X} →
    load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x{code[23]:08X} →
    load 4 (wrap (s.registers.pc + 8)) s.bytes ≡ 0x{code[24]:08X} →
    load 4 (wrap (s.registers.pc + 12)) s.bytes ≡ 0x{code[25]:08X} →
    main_branch s
      (load 4 s.registers.pc s.bytes)
      (load 4 (wrap (s.registers.pc + 4)) s.bytes)
      (load 4 (wrap (s.registers.pc + 8)) s.bytes)
      (load 4 (wrap (s.registers.pc + 12)) s.bytes)
unfolding decode decode_more
select_main s zero ha hb hc hd = rw (ha, hb, hc, hd, zero)
  (refl, refl, refl, refl, refl, refl, refl, refl,
   omega, omega, omega, omega, refl, refl, omega, refl)

pub select_other : (s : Machine) →
    eqb (reg s.registers 14) 0 ≡ false →
    load 4 s.registers.pc s.bytes ≡ 0x{code[22]:08X} →
    load 4 (wrap (s.registers.pc + 16)) s.bytes ≡ 0x{code[26]:08X} →
    load 4 (wrap (s.registers.pc + 20)) s.bytes ≡ 0x{code[27]:08X} →
    other_branch s
      (load 4 s.registers.pc s.bytes)
      (load 4 (wrap (s.registers.pc + 16)) s.bytes)
      (load 4 (wrap (s.registers.pc + 20)) s.bytes)
unfolding decode decode_more
select_other s nz ha hb hc = rw (ha, hb, hc, nz)
  (refl, refl, refl, refl, refl, refl,
   omega, omega, omega, refl, refl, omega, refl)

pub write_request : (s : Machine) →
    load 4 s.registers.pc s.bytes ≡ 0x{code[28]:08X} →
    load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x{code[29]:08X} →
    load 4 (wrap (s.registers.pc + 8)) s.bytes ≡ 0x{code[30]:08X} →
    load 4 (wrap (s.registers.pc + 12)) s.bytes ≡ 0x{code[31]:08X} →
    write_then_trap s
      (load 4 s.registers.pc s.bytes)
      (load 4 (wrap (s.registers.pc + 4)) s.bytes)
      (load 4 (wrap (s.registers.pc + 8)) s.bytes)
      (load 4 (wrap (s.registers.pc + 12)) s.bytes)
unfolding decode decode_more
write_request s ha hb hc hd = rw (ha, hb, hc, hd)
  (refl, refl, refl, refl, omega, omega, refl, refl, refl, refl, refl, refl, refl, refl)

pub return_to_trap : (s : Machine) →
    load 4 s.registers.pc s.bytes ≡ 0x{code[31]:08X} →
    load 4 (wrap (s.registers.pc + (2 ^ 64 - 44))) s.bytes ≡ 0x{code[20]:08X} →
    load 4 (wrap (wrap (s.registers.pc + (2 ^ 64 - 44)) + 4)) s.bytes ≡ 0x{code[21]:08X} →
    back_to_trap s (load 4 s.registers.pc s.bytes)
unfolding decode decode_more
return_to_trap s ha hb hc = rw (ha, hb, hc)
  (refl, refl, refl, refl, omega, refl, refl)

-- Rewrite a single 4-instruction range check into a concrete state
-- specification, without expanding nested eliminators or assuming funext.
abbrev skips : Machine → Machine → Type 0
skips s w =
  (w.registers.pc ≡ wrap (s.registers.pc + 16))
  × (w.bytes ≡ s.bytes)
  × (w.registers.sp ≡ s.registers.sp)
  × (reg w.registers 0 ≡ reg s.registers 0)
  × (reg w.registers 1 ≡ reg s.registers 1)
  × (reg w.registers 2 ≡ reg s.registers 2)
  × (reg w.registers 10 ≡ reg s.registers 10)
  × (reg w.registers 14 ≡ reg s.registers 14)
  × (reg w.registers 15 ≡ reg s.registers 15)

-- Compose all five range checks from _overflow entry through the trap block.
pub no_candidate_traps : (s0 s1 s2 s3 s4 s5 : Machine) →
    skips s0 s1 → skips s1 s2 → skips s2 s3 → skips s3 s4 → skips s4 s5 →
    load 4 (wrap (s0.registers.pc + 80)) s0.bytes ≡ 0xD4200020 →
    load 4 (wrap (s0.registers.pc + 84)) s0.bytes ≡ 0x00000000 →
    (s5.registers.pc ≡ wrap (s0.registers.pc + 80))
    × (s5.bytes ≡ s0.bytes)
    × (s5.registers.sp ≡ s0.registers.sp)
    × (reg s5.registers 14 ≡ reg s0.registers 14)
    × (reg s5.registers 15 ≡ reg s0.registers 15)
    × (load 4 s5.registers.pc s5.bytes ≡ 0xD4200020)
    × (load 4 (wrap (s5.registers.pc + 4)) s5.bytes ≡ 0x00000000)
no_candidate_traps s0 s1 s2 s3 s4 s5 (p1, b1, sp1, _, _, _, _, r141, r151)
  (p2, b2, sp2, _, _, _, _, r142, r152) (p3, b3, sp3, _, _, _, _, r143, r153)
  (p4, b4, sp4, _, _, _, _, r144, r154) (p5, b5, sp5, _, _, _, _, r145, r155) ft0 ft1 =
  let pc : s5.registers.pc ≡ wrap (s0.registers.pc + 80) =
    rw (p5, p4, p3, p2, p1) omega in
  let mem : s5.bytes ≡ s0.bytes =
    rw (b5, b4, b3, b2, b1) refl in
  let stack : s5.registers.sp ≡ s0.registers.sp =
    rw (sp5, sp4, sp3, sp2, sp1) refl in
  let r14 : reg s5.registers 14 ≡ reg s0.registers 14 =
    rw (r145, r144, r143, r142, r141) refl in
  let r15 : reg s5.registers 15 ≡ reg s0.registers 15 =
    rw (r155, r154, r153, r152, r151) refl in
  let step_addr : wrap (wrap (s0.registers.pc + 80) + 4) ≡ wrap (s0.registers.pc + 84) =
    omega in
  (pc, mem, stack, r14, r15, rw (pc, mem) ft0, rw (pc, mem, step_addr) ft1)

-- Derive `skips s w` directly from a concrete 4-instruction range check and
-- nonzero shifted distance, without assuming an abstract `skips` premise.
abbrev step_one : Machine → ℕ → Machine
step_one s w = elim (decode w) [ none ↦ s | some i ↦ execute i s ]

abbrev step4_result : Machine → ℕ → ℕ → ℕ → ℕ → Machine
step4_result s a b c d = step_one (step_one (step_one (step_one s a) b) c) d
"""
    count += 1
    for idx, reg in enumerate(CANDIDATES):
        off = idx * 4
        a, b, c, d = code[off:off + 4]
        proof += f"""
pub skip_x{reg} : (s : Machine) →
    eqb (shifted_of s {reg}) 0 ≡ false →
    load 4 s.registers.pc s.bytes ≡ 0x{a:08X} →
    load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x{b:08X} →
    load 4 (wrap (s.registers.pc + 8)) s.bytes ≡ 0x{c:08X} →
    load 4 (wrap (s.registers.pc + 12)) s.bytes ≡ 0x{d:08X} →
    skips s (step4_result s (load 4 s.registers.pc s.bytes)
      (load 4 (wrap (s.registers.pc + 4)) s.bytes)
      (load 4 (wrap (s.registers.pc + 8)) s.bytes)
      (load 4 (wrap (s.registers.pc + 12)) s.bytes))
unfolding decode decode_more
skip_x{reg} s miss ha hb hc hd =
  rw (ha, hb, hc, hd) (rw miss omega, refl, refl, refl, refl, refl, refl, refl, refl)
"""
        count += 1

    # Compose the five derived `skip_x*` steps pinned to OVERFLOW_ENTRY.
    proof += f"""
pub overflow_entry_traps : (s0 : Machine) →
    s0.registers.pc ≡ OVERFLOW_ENTRY →
    eqb (shifted_of s0 4) 0 ≡ false →
    eqb (shifted_of s0 0) 0 ≡ false →
    eqb (shifted_of s0 1) 0 ≡ false →
    eqb (shifted_of s0 2) 0 ≡ false →
    eqb (shifted_of s0 10) 0 ≡ false →
    {"".join(f"load 4 (wrap (OVERFLOW_ENTRY + {4*i})) s0.bytes ≡ 0x{code[i]:08X} →\n    " for i in range(22))}let s1 = step4_result s0 (load 4 s0.registers.pc s0.bytes) (load 4 (wrap (s0.registers.pc + 4)) s0.bytes) (load 4 (wrap (s0.registers.pc + 8)) s0.bytes) (load 4 (wrap (s0.registers.pc + 12)) s0.bytes) in
    let s2 = step4_result s1 (load 4 s1.registers.pc s1.bytes) (load 4 (wrap (s1.registers.pc + 4)) s1.bytes) (load 4 (wrap (s1.registers.pc + 8)) s1.bytes) (load 4 (wrap (s1.registers.pc + 12)) s1.bytes) in
    let s3 = step4_result s2 (load 4 s2.registers.pc s2.bytes) (load 4 (wrap (s2.registers.pc + 4)) s2.bytes) (load 4 (wrap (s2.registers.pc + 8)) s2.bytes) (load 4 (wrap (s2.registers.pc + 12)) s2.bytes) in
    let s4 = step4_result s3 (load 4 s3.registers.pc s3.bytes) (load 4 (wrap (s3.registers.pc + 4)) s3.bytes) (load 4 (wrap (s3.registers.pc + 8)) s3.bytes) (load 4 (wrap (s3.registers.pc + 12)) s3.bytes) in
    let s5 = step4_result s4 (load 4 s4.registers.pc s4.bytes) (load 4 (wrap (s4.registers.pc + 4)) s4.bytes) (load 4 (wrap (s4.registers.pc + 8)) s4.bytes) (load 4 (wrap (s4.registers.pc + 12)) s4.bytes) in
    (s5.registers.pc ≡ wrap (OVERFLOW_ENTRY + 80))
    × (s5.bytes ≡ s0.bytes)
    × (s5.registers.sp ≡ s0.registers.sp)
    × (reg s5.registers 14 ≡ reg s0.registers 14)
    × (reg s5.registers 15 ≡ reg s0.registers 15)
    × (load 4 s5.registers.pc s5.bytes ≡ 0xD4200020)
    × (load 4 (wrap (s5.registers.pc + 4)) s5.bytes ≡ 0x00000000)
overflow_entry_traps s0 at_entry m4 m0 m1 m2 m10 {" ".join(f"f{i}" for i in range(22))} =
  let a0 : wrap (OVERFLOW_ENTRY + 0) ≡ OVERFLOW_ENTRY = omega in
  let o1 : wrap (OVERFLOW_ENTRY + 4) ≡ wrap (OVERFLOW_ENTRY + 4) = refl in
  let o2 : wrap (OVERFLOW_ENTRY + 8) ≡ wrap (OVERFLOW_ENTRY + 8) = refl in
  let o3 : wrap (OVERFLOW_ENTRY + 12) ≡ wrap (OVERFLOW_ENTRY + 12) = refl in
  let k1 = skip_x4 s0 m4 (rw (at_entry, a0) f0) (rw (at_entry, o1) f1) (rw (at_entry, o2) f2) (rw (at_entry, o3) f3) in
  let s1 = step4_result s0 (load 4 s0.registers.pc s0.bytes) (load 4 (wrap (s0.registers.pc + 4)) s0.bytes) (load 4 (wrap (s0.registers.pc + 8)) s0.bytes) (load 4 (wrap (s0.registers.pc + 12)) s0.bytes) in
  let p1 : s1.registers.pc ≡ wrap (OVERFLOW_ENTRY + 16) = rw (k1.0, at_entry) omega in
  let o5 : wrap (wrap (OVERFLOW_ENTRY + 16) + 4) ≡ wrap (OVERFLOW_ENTRY + 20) = omega in
  let o6 : wrap (wrap (OVERFLOW_ENTRY + 16) + 8) ≡ wrap (OVERFLOW_ENTRY + 24) = omega in
  let o7 : wrap (wrap (OVERFLOW_ENTRY + 16) + 12) ≡ wrap (OVERFLOW_ENTRY + 28) = omega in
  let k2 = skip_x0 s1 (rw (k1.3, k1.8) m0) (rw (p1, k1.1) f4) (rw (p1, k1.1, o5) f5) (rw (p1, k1.1, o6) f6) (rw (p1, k1.1, o7) f7) in
  let s2 = step4_result s1 (load 4 s1.registers.pc s1.bytes) (load 4 (wrap (s1.registers.pc + 4)) s1.bytes) (load 4 (wrap (s1.registers.pc + 8)) s1.bytes) (load 4 (wrap (s1.registers.pc + 12)) s1.bytes) in
  let p2 : s2.registers.pc ≡ wrap (OVERFLOW_ENTRY + 32) = rw (k2.0, p1) omega in
  let m12 : s2.bytes ≡ s0.bytes = rw (k2.1, k1.1) refl in
  let o9 : wrap (wrap (OVERFLOW_ENTRY + 32) + 4) ≡ wrap (OVERFLOW_ENTRY + 36) = omega in
  let o10 : wrap (wrap (OVERFLOW_ENTRY + 32) + 8) ≡ wrap (OVERFLOW_ENTRY + 40) = omega in
  let o11 : wrap (wrap (OVERFLOW_ENTRY + 32) + 12) ≡ wrap (OVERFLOW_ENTRY + 44) = omega in
  let k3 = skip_x1 s2 (rw (k2.4, k1.4, k2.8, k1.8) m1) (rw (p2, m12) f8) (rw (p2, m12, o9) f9) (rw (p2, m12, o10) f10) (rw (p2, m12, o11) f11) in
  let s3 = step4_result s2 (load 4 s2.registers.pc s2.bytes) (load 4 (wrap (s2.registers.pc + 4)) s2.bytes) (load 4 (wrap (s2.registers.pc + 8)) s2.bytes) (load 4 (wrap (s2.registers.pc + 12)) s2.bytes) in
  let p3 : s3.registers.pc ≡ wrap (OVERFLOW_ENTRY + 48) = rw (k3.0, p2) omega in
  let m13 : s3.bytes ≡ s0.bytes = rw (k3.1, m12) refl in
  let o13 : wrap (wrap (OVERFLOW_ENTRY + 48) + 4) ≡ wrap (OVERFLOW_ENTRY + 52) = omega in
  let o14 : wrap (wrap (OVERFLOW_ENTRY + 48) + 8) ≡ wrap (OVERFLOW_ENTRY + 56) = omega in
  let o15 : wrap (wrap (OVERFLOW_ENTRY + 48) + 12) ≡ wrap (OVERFLOW_ENTRY + 60) = omega in
  let k4 = skip_x2 s3 (rw (k3.5, k2.5, k1.5, k3.8, k2.8, k1.8) m2) (rw (p3, m13) f12) (rw (p3, m13, o13) f13) (rw (p3, m13, o14) f14) (rw (p3, m13, o15) f15) in
  let s4 = step4_result s3 (load 4 s3.registers.pc s3.bytes) (load 4 (wrap (s3.registers.pc + 4)) s3.bytes) (load 4 (wrap (s3.registers.pc + 8)) s3.bytes) (load 4 (wrap (s3.registers.pc + 12)) s3.bytes) in
  let p4 : s4.registers.pc ≡ wrap (OVERFLOW_ENTRY + 64) = rw (k4.0, p3) omega in
  let m14 : s4.bytes ≡ s0.bytes = rw (k4.1, m13) refl in
  let o17 : wrap (wrap (OVERFLOW_ENTRY + 64) + 4) ≡ wrap (OVERFLOW_ENTRY + 68) = omega in
  let o18 : wrap (wrap (OVERFLOW_ENTRY + 64) + 8) ≡ wrap (OVERFLOW_ENTRY + 72) = omega in
  let o19 : wrap (wrap (OVERFLOW_ENTRY + 64) + 12) ≡ wrap (OVERFLOW_ENTRY + 76) = omega in
  let k5 = skip_x10 s4 (rw (k4.6, k3.6, k2.6, k1.6, k4.8, k3.8, k2.8, k1.8) m10) (rw (p4, m14) f16) (rw (p4, m14, o17) f17) (rw (p4, m14, o18) f18) (rw (p4, m14, o19) f19) in
  let s5 = step4_result s4 (load 4 s4.registers.pc s4.bytes) (load 4 (wrap (s4.registers.pc + 4)) s4.bytes) (load 4 (wrap (s4.registers.pc + 8)) s4.bytes) (load 4 (wrap (s4.registers.pc + 12)) s4.bytes) in
  let base = no_candidate_traps s0 s1 s2 s3 s4 s5 k1 k2 k3 k4 k5 (rw at_entry f20) (rw at_entry f21) in
  (rw (base.0, at_entry) omega, base.1, base.2, base.3, base.4, base.5, base.6)
"""
    count += 15
    return proof, count


def controls(checker, elf):
    pc, raw = symbols(elf, {b"_overflow": None}, max_bytes=512)[b"_overflow"]

    def mutated(offset, value, fmt="<I"):
        buf = bytearray(elf)
        struct.pack_into(fmt, buf, pc + offset, value)
        return bytes(buf)

    for label, offset, value, expected in (
        ("wrong candidate reg", 0x00, 0xCB0501F0, "in `check_x4`"),
        ("inverted cbz", 0x0C, 0xB5000270, "in `check_x4`"),
        ("wrong shift", 0x08, 0xD369FE10, "in `check_x4`"),
        ("wrong trap word", 0x50, 0xD503201F, "in `trap_words`"),
        ("wrong main length", 0x60, 0xD2800942, "in `select_main`"),
        ("wrong other length", 0x6C, 0xD28009E2, "in `select_other`"),
        ("wrong fd", 0x70, 0xD2800020, "in `write_request`"),
        ("wrong syscall", 0x74, 0xD28007E8, "in `write_request`"),
        ("wrong back-edge", 0x7C, 0x17FFFFF6, "in `write_request`"),
    ):
        proof, count = generate(mutated(offset, value))
        try:
            LEAVES["check_module"](checker, proof, count)
        except ValueError as error:
            if expected not in str(error):
                raise ValueError(f"{label}: unexpected error {error}") from error
        else:
            raise ValueError(f"accepted mutated overflow handler: {label}")

    buf = bytearray(elf)
    buf[pc + 0x80] ^= 1
    try:
        generate(bytes(buf))
    except ValueError as error:
        if "unexpected main stack-overflow diagnostic" not in str(error):
            raise
    else:
        raise ValueError("accepted mutated diagnostic message")
    print("all 10 overflow handler negative controls rejected", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", type=Path)
    parser.add_argument("--checker", type=Path, default=Path("antt-linux"))
    parser.add_argument("--test", action="store_true", help="also run negative controls")
    args = parser.parse_args()
    data = args.elf.read_bytes()
    proof, count = generate(data)
    LEAVES["check_module"](args.checker.resolve(), proof, count)
    print(f"checked {count} overflow handler theorems, image SHA256 {sha256(data).hexdigest()}", flush=True)
    if args.test:
        controls(args.checker.resolve(), data)
