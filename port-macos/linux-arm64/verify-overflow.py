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
abbrev range_check : Machine → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → Type 0
range_check s r trap_off a b c d =
  let diff = wrap (wrap (total (reg s.registers 15) (invert (reg s.registers r)) 1)) in
  let shifted = wrap (wrap (wrap (total diff (invert 1) 1)) / 2 ^ 40) in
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
    _, code = words_of(elf, entry)
    proof = HEADER
    count = 0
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
   omega, refl, omega, refl, omega, refl, refl, refl, refl, refl,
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
"""
    count += 10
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
