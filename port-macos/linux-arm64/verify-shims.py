#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prove the compiler's linked ARM64 transfers into the AnTT table."""
import argparse
import re
import struct
from hashlib import sha256
from pathlib import Path
from verified import HERE, LEAVES
from native_elf import layout, layout_with_rela, symbol_entries
from standalone import GUARD, START, check_entry, imports

HEADER = """-- SPDX-License-Identifier: Apache-2.0
from Arm64.Decode use decode, decode_more
from Arm64.Execute use Bytes, Access, Machine, access_of, execute, is_predictable, load, stored, reads, wrap
from Arm64.State use reg, with_pc, with_reg
from Arm64.Richer use decode_richer
from IntegerFlags.Translation use entry
from IntegerFlags.Fetch use advance
from IntegerFlags.Linked use extent
from Prim.Native.Nat use ℕ, ◌/◌, ◌+◌, ◌*◌, ◌^◌, ◌-◌
from native.Bool use eqb, leb, ltb
from native.List use get_or
from native.Bits use zero-bit_or
from std.Bool use Bool, cond, true, false, ◌&&◌
from std.List use [], ◌∷◌
from std.Option use Option, none, some
from std.Path use refl, sym, ◌≡◌

abbrev transfer : Machine → ℕ → ℕ → ℕ → Type 0
transfer s index first second =
  let p = wrap (reg s.registers 27 + 8 * index) in
  let target = load 8 p s.bytes in
  elim (decode first) [
    none ↦ (some s ≡ none)
    | some i ↦
      let t = execute i s in
      (is_predictable i ≡ true)
      × (access_of i s.registers ≡ some (reads p 8))
      × (t.registers.pc ≡ wrap (s.registers.pc + 4))
      × (t.bytes ≡ s.bytes)
      × elim (decode second) [
          none ↦ (some t ≡ none)
          | some j ↦
            (is_predictable j ≡ true)
            × (access_of j t.registers ≡ none)
            × (execute j t ≡ record s {
                registers = with_pc (wrap target) (with_reg 16 target s.registers);
              })
        ]
  ]

-- The first instruction must establish the second fetch address and
-- preserve every byte. Thus both inputs can be read from the entry state.
abbrev dispatch : Machine → ℕ → Type 0
dispatch s index = transfer s index (load 4 s.registers.pc s.bytes)
  (load 4 (wrap (s.registers.pc + 4)) s.bytes)

abbrev legacy : Machine → ℕ → ℕ → ℕ → Type 0
legacy v index first second =
  load 4 v.registers.pc v.bytes ≡ first →
  load 4 (wrap (v.registers.pc + 4)) v.bytes ≡ second → dispatch v index

abbrev route : (Machine → ℕ → ℕ → ℕ → Type 0) → Machine → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → Type 0
route continuation s a b c dest index first second =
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
              (is_predictable i ≡ true) × (is_predictable j ≡ true) × (is_predictable k ≡ true)
              × (access_of i s.registers ≡ none) × (access_of j t.registers ≡ none)
              × (access_of k u.registers ≡ none)
              × (t.registers.pc ≡ wrap (s.registers.pc + 4)) × (t.bytes ≡ s.bytes)
              × (u.registers.pc ≡ wrap (s.registers.pc + 8)) × (u.bytes ≡ s.bytes)
              × (v.registers.pc ≡ wrap dest)
              × (reg v.registers 30 ≡ wrap (s.registers.pc + 12))
              × (reg v.registers 27 ≡ reg s.registers 27)
              × (v.bytes ≡ s.bytes)
              × continuation v index first second
          ]
      ]
  ]
"""


def pages(start):
    rows = (("page_key", *start[7:9], 0, 6, 8, "(2 ^ 64 - 8)"),
            ("page_4k", *start[9:11], 1, 4096, 32, 8),
            ("page_16k", *start[11:13], 1, 16384, 24, 8))
    proof = ""
    for name, cmp, branch, reg, key, yes, no in rows:
        proof += f"""
pub {name} : (s : Machine) →
    load 4 s.registers.pc s.bytes ≡ 0x{cmp:08X} →
    load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x{branch:08X} →
    decision s (load 4 s.registers.pc s.bytes) (load 4 (wrap (s.registers.pc + 4)) s.bytes)
      {reg} {key} {yes} {no}
unfolding decode decode_more decode_richer
{name} s a b = rw (a, b) (refl, refl, refl, refl,
    (refl, refl, refl, refl, refl, refl, refl,
      λ equal. rw equal omega,
      λ different.
        let nz : eqb (wrap (wrap (reg s.registers {reg}) + (2 ^ 64 - 1 - {key}) + 1)) 0 ≡ false =
          grind_qf only (different) in
        rw nz omega))
"""
    return proof


# MOV X3,X4 / MOV X16,#8 / ADD X7,X3,X16 / MOV X9,X7 / LDUR X2,[X7] / MOV X6,#0
ARGV = (0xAA0403E3, 0xD2800110, 0x8B100067, 0xAA0703E9, 0xF84000E2, 0xD2800006)


# LDUR, pointer increment, portable carry flip, unsigned maximum,
# null check and the backwards branch. The exit skips the veneer.
SCAN = (0xF84000E0, 0xD2800111, 0xAB1100E7, 0xD53B4210, 0xD2630210,
        0xD51B4210, 0xAA0603F1, 0xEB11001F, 0x9A868006, 0xD2800011,
        0xEB11001F, 0x540000C0, 0x17FFFFF4)


# Save the maximum argument pointer, then scan through its first NUL.
STRING = (0xAA0603E8, 0x384000C0, 0xD2800031, 0xAB1100C6, 0xD53B4210,
          0xD2630210, 0xD51B4210, 0xD2800011, 0xEB11001F, 0x540000C0, 0x17FFFFF7)
ENTRY_BYTES = 888  # through the adapter RET
RUNTIME_BYTES = 2024 - 992


def string_model():
    run = "advance (" * 9 + "state" + ")" * 9
    return f"""
abbrev string_test : Option Machine → Option Machine
string_test state = {run}

-- The spine counts nonzero bytes, ending at the first NUL.
abbrev nul : Env → ℕ → Bytes → Type 0
nul sentinel p mem = wrap (load 1 p mem) ≡ 0
nul (pointer rest) p mem =
    (eqb (wrap (load 1 p mem)) 0 ≡ false) × nul rest (wrap (p + 1)) mem

abbrev string_walk : Env → Option Machine → Option Machine
string_walk sentinel state = string_test state
string_walk (pointer rest) state = string_walk rest (advance (string_test state))

abbrev string_at : ℕ → ℕ → ℕ → ℕ → ℕ → Bytes → Option Machine → Type 0
string_at address origin env p begin mem = pointer_at (λ x _ _. x ≡ begin) address origin env p mem
"""


def byte_loads(base):
    return "\n".join(f"    load 4 {base+4*i} mem ≡ {word:#x} →" for i, word in enumerate(STRING[1:]))


def byte_loop(base, name):
    loads = byte_loads(base)
    args = " ".join(f"w{i}" for i in range(1, len(STRING)))
    return f"""
pub {name}_round : (s : Machine) (mem : Bytes) →
    s.registers.pc ≡ {base} → s.bytes ≡ mem →
{loads}
    let result = string_test (some s) in
    let v = recover result s in
    let p = reg s.registers 6 in
    let x = wrap (load 1 p mem) in
    (result ≡ some v) × (v.registers.pc ≡ cond (eqb x 0) {base+56} {base+36})
    × (reg v.registers 6 ≡ wrap (p + 1))
    × (reg v.registers 7 ≡ reg s.registers 7)
    × (v.bytes ≡ mem) × (reg v.registers 2 ≡ reg s.registers 2)
    × (reg v.registers 9 ≡ reg s.registers 9)
    × (reg v.registers 27 ≡ reg s.registers 27)
    × (reg v.registers 28 ≡ reg s.registers 28)
    × (reg v.registers 8 ≡ reg s.registers 8)
    × (reg v.registers 1 ≡ reg s.registers 1)
    × (reg v.registers 10 ≡ reg s.registers 10) × (reg v.registers 4 ≡ reg s.registers 4)
unfolding decode decode_more decode_richer
{name}_round s mem pos bytes {args} =
    rw (pos, bytes, w1, w2, w3, w4, w5, w6, w7, w8, w9)
        (refl, grind_qf only, omega, refl, refl, refl, refl, refl, refl, refl, refl, refl, refl)

pub {name}_loop : (keep : ℕ → ℕ → ℕ → Type 0) (xs : Env) (s : Machine) (origin env p : ℕ) (mem : Bytes) →
{loads}
    pointer_at keep {base} origin env p mem (some s) →
    nul xs p mem →
    pointer_at keep {base+56} origin env (wrap (p + pointer_count xs + 1)) mem
        (string_walk xs (some s))
unfolding decode decode_more decode_richer
{name}_loop keep sentinel s origin env p mem {args} h done =
    let r = {name}_round s mem h.0 h.3 {args} in
    rw r.0 (rw (r.1, h.2, done) refl, rw r.3 h.1, rw (r.2, h.2) omega,
        r.4, rw r.5 h.4, rw r.6 h.5, rw r.7 h.6, rw r.8 h.7, rw (r.9, r.10, r.11) h.8, rw r.12 h.9)
{name}_loop keep (pointer xs) s origin env p mem {args} h done =
    let r = {name}_round s mem h.0 h.3 {args} in
    let t = recover (string_test (some s)) s in
    let here : t.registers.pc ≡ {base+36} = rw (r.1, h.2, done.0) refl in
    let next = advance (some t) in
    let u = recover next t in
    let live : next ≡ some u = rw (here, r.4, w10) refl in
    let step : pointer_at keep {base} origin env (wrap (p + 1)) mem (some u) =
        rw (here, r.4, w10) (refl, rw r.3 h.1, rw (r.2, h.2) refl, refl,
            rw r.5 h.4, rw r.6 h.5, rw r.7 h.6, rw r.8 h.7, rw (r.9, r.10, r.11) h.8, rw r.12 h.9) in
    let dist : wrap (p + pointer_count (pointer xs) + 1) ≡
        wrap (wrap (p + 1) + pointer_count xs + 1) = omega in
    rw (r.0, live, dist) ({name}_loop keep xs u origin env (wrap (p + 1)) mem {args} step done.1)
"""


def scan_string(pc):
    loads = f"    load 4 {pc+1084} mem ≡ {STRING[0]:#x} →\n" + byte_loads(pc + 1088)
    args = " ".join(f"w{i}" for i in range(1, len(STRING)))
    return f"""
pub begin_string : (xs : Env) (state : Option Machine) (origin env p : ℕ) (mem : Bytes) →
{loads}
    argv_at {pc+1084} origin env p mem state → nul xs p mem →
    string_at {pc+1144} origin env (wrap (p + pointer_count xs + 1)) p mem
        (string_walk xs (advance state))
unfolding decode decode_more decode_richer
begin_string xs none origin env p mem w0 {args} h done = absurd h
begin_string xs (some s) origin env p mem w0 {args} h done =
    let next = advance (some s) in
    let u = recover next s in
    let live : next ≡ some u = rw (h.0, h.3, w0) refl in
    let step : string_at {pc+1088} origin env p p mem (some u) =
        rw (h.0, h.3, w0, zero-bit_or (reg s.registers 6))
            (refl, h.1, h.2, refl, h.4, h.5, h.6, h.7, omega (h.2), h.9) in
    rw live (string_loop (λ x _ _. x ≡ p) xs u origin env p mem {args} step done)

abbrev env_ready : ℕ → ℕ → ℕ → ℕ → Bytes → Option Machine → Type 0
env_ready origin env last begin mem state = elim state [
    none ↦ ⊥
    | some s ↦ (s.registers.pc ≡ {pc+1156}) × (reg s.registers 7 ≡ env)
      × (reg s.registers 6 ≡ begin) × (s.bytes ≡ mem)
      × (reg s.registers 2 ≡ wrap (load 8 origin mem))
      × (reg s.registers 9 ≡ origin) × (reg s.registers 27 ≡ 0)
      × (reg s.registers 28 ≡ {pc+80}) × (reg s.registers 8 ≡ begin)
      × (reg s.registers 1 ≡ last) × (reg s.registers 10 ≡ env)
      × (reg s.registers 4 ≡ stack_base origin 8)
]

pub env_setup : (state : Option Machine) (origin env last begin : ℕ) (mem : Bytes) →
    load 4 {pc+1144} mem ≡ 0xAA0603E1 →
    load 4 {pc+1148} mem ≡ 0xAA0703EA →
    load 4 {pc+1152} mem ≡ 0xAA0803E6 →
    string_at {pc+1144} origin env last begin mem state →
    env_ready origin env last begin mem (advance (advance (advance state)))
unfolding decode decode_more decode_richer
env_setup none origin env last begin mem w0 w1 w2 h = absurd h
env_setup (some s) origin env last begin mem w0 w1 w2 h =
    rw (h.0, h.3, w0, w1, w2, zero-bit_or (reg s.registers 6),
        zero-bit_or (reg s.registers 7), zero-bit_or (reg s.registers 8))
       (refl, h.1, omega (h.8), refl, h.4, h.5, h.6, h.7, h.8, omega (h.2), omega (h.1), h.9)
"""


def scan_tail(pc):
    loads = byte_loads(pc + 1224)
    tail_loads = byte_loads(pc + 1284)
    args = " ".join(f"w{i}" for i in range(1, len(STRING)))
    return f"""
pub walk_env_string : (xs : Env) (state : Option Machine) (origin aux p best last env : ℕ) (mem : Bytes) →
{loads}
    pointer_at (env_frame_saved best last env) {pc+1224} origin aux p mem state →
    nul xs p mem →
    pointer_at (env_frame_saved best last env) {pc+1280} origin aux
        (wrap (p + pointer_count xs + 1)) mem (string_walk xs state)
walk_env_string xs none origin aux p best last env mem {args} h done = absurd h
walk_env_string xs (some s) origin aux p best last env mem {args} h done =
    env_string_loop (env_frame_saved best last env) xs s origin aux p mem {args} h done

pub walk_tail_string : (xs : Env) (state : Option Machine) (origin aux p best last env : ℕ) (mem : Bytes) →
    load 4 {pc+1280} mem ≡ 0xAA0603E8 →
{tail_loads}
    pointer_at (env_frame_saved best last env) {pc+1280} origin aux p mem state →
    nul xs p mem →
    pointer_at (env_frame_saved p last env) {pc+1340} origin aux
        (wrap (p + pointer_count xs + 1)) mem (string_walk xs (advance state))
unfolding decode decode_more decode_richer
walk_tail_string xs none origin aux p best last env mem w0 {args} h done = absurd h
walk_tail_string xs (some s) origin aux p best last env mem w0 {args} h done =
    let next = advance (some s) in
    let u = recover next s in
    let live : next ≡ some u = rw (h.0, h.3, w0) refl in
    let step : pointer_at (env_frame_saved p last env) {pc+1284} origin aux p mem (some u) =
        rw (h.0, h.3, w0, zero-bit_or (reg s.registers 6))
            (refl, h.1, h.2, refl, h.4, h.5, h.6, h.7, (omega (h.2), h.8.1, h.8.2), h.9) in
    rw live (tail_string_loop (env_frame_saved p last env) xs u origin aux p mem {args} step done)
"""


def pointer_model(pc):
    run = "advance (" * 12 + "state" + ")" * 12
    return f"""
abbrev argv_test : Option Machine → Option Machine
argv_test state = {run}

abbrev larger_pointer : ℕ → ℕ → ℕ
larger_pointer value best = cond (ltb best value) value best

abbrev highest : Env → ℕ → ℕ → Bytes → ℕ
highest sentinel p best mem = best
highest (pointer rest) p best mem =
    highest rest (wrap (p + 8)) (larger_pointer (wrap (load 8 p mem)) best) mem

abbrev pointer_count : Env → ℕ
pointer_count sentinel = 0
pointer_count (pointer rest) = pointer_count rest + 1

pub cursor_distance : (args : Env) (p : ℕ) →
    aux_address args p ≡ wrap (p + 8 * pointer_count args + 8)
cursor_distance sentinel p = omega
cursor_distance (pointer rest) p = omega (cursor_distance rest (wrap (p + 8)))

pub argv_to_env : (s : Machine) (args : Env) →
    let p = wrap (wrap s.registers.sp + 0) in
    load 8 p s.bytes ≡ pointer_count args →
    aux_address args (wrap (s.registers.sp + 8)) ≡ initial_env s
argv_to_env s args count = omega (cursor_distance args (wrap (s.registers.sp + 8)), count)

abbrev argv_walk : Env → Option Machine → Option Machine
argv_walk sentinel state = argv_test state
argv_walk (pointer rest) state = argv_walk rest (advance (argv_test state))

abbrev pointer_at : (ℕ → ℕ → ℕ → Type 0) → ℕ → ℕ → ℕ → ℕ → Bytes → Option Machine → Type 0
pointer_at keep address origin p best mem state = elim state [
    none ↦ ⊥
    | some s ↦ (s.registers.pc ≡ address) × (reg s.registers 7 ≡ p)
      × (reg s.registers 6 ≡ best) × (s.bytes ≡ mem)
      × (reg s.registers 2 ≡ wrap (load 8 origin mem))
      × (reg s.registers 9 ≡ origin) × (reg s.registers 27 ≡ 0)
      × (reg s.registers 28 ≡ {pc+80})
      × (keep (reg s.registers 8) (reg s.registers 1) (reg s.registers 10))
      × (reg s.registers 4 ≡ stack_base origin 8)
]

abbrev argv_at : ℕ → ℕ → ℕ → ℕ → Bytes → Option Machine → Type 0
argv_at = pointer_at (λ x _ _. x ≡ x)
"""


def pointer_loop(base, name):
    # Same instructions at two PCs. Check their fetches independently.
    loads = "\n".join(f"    load 4 {base+i*4} mem ≡ {word:#x} →" for i, word in enumerate(SCAN))
    args = " ".join(f"w{i}" for i in range(len(SCAN)))
    proof = f"""
pub {name}_round : (s : Machine) (mem : Bytes) →
    s.registers.pc ≡ {base} → s.bytes ≡ mem →
{loads}
    let result = argv_test (some s) in
    let v = recover result s in
    let p = reg s.registers 7 in
    let x = wrap (load 8 p mem) in
    (result ≡ some v) × (v.registers.pc ≡ cond (eqb x 0) {base+68} {base+48})
    × (reg v.registers 7 ≡ wrap (p + 8))
    × (reg v.registers 6 ≡ larger_pointer x (reg s.registers 6))
    × (v.bytes ≡ mem) × (reg v.registers 2 ≡ reg s.registers 2)
    × (reg v.registers 9 ≡ reg s.registers 9)
    × (reg v.registers 27 ≡ reg s.registers 27)
    × (reg v.registers 28 ≡ reg s.registers 28)
    × (reg v.registers 8 ≡ reg s.registers 8)
    × (reg v.registers 1 ≡ reg s.registers 1)
    × (reg v.registers 10 ≡ reg s.registers 10) × (reg v.registers 4 ≡ reg s.registers 4)
unfolding decode decode_more decode_richer
{name}_round s mem pos bytes w0 w1 w2 w3 w4 w5 w6 w7 w8 w9 w10 w11 w12 =
    rw (pos, bytes, w0, w1, w2, w3, w4, w5, w6, w7, w8, w9, w10, w11, zero-bit_or (reg s.registers 6))
        (refl, grind_qf only, omega, grind_qf only, refl, refl, refl, refl, refl, refl, refl, refl, refl)

pub {name}_loop : (keep : ℕ → ℕ → ℕ → Type 0) (xs : Env) (s : Machine) (origin p best : ℕ) (mem : Bytes) →
{loads}
    pointer_at keep {base} origin p best mem (some s) →
    terminated xs p mem →
    pointer_at keep {base+68} origin (aux_address xs p) (highest xs p best mem) mem (argv_walk xs (some s))
unfolding decode decode_more decode_richer
{name}_loop keep sentinel s origin p best mem {args} h done =
    let r = {name}_round s mem h.0 h.3 {args} in
    rw r.0 (rw (r.1, h.1, done) refl, rw (r.2, h.1) refl,
        rw (r.3, h.1, done, h.2) (grind_qf only), r.4, rw r.5 h.4,
        rw r.6 h.5, rw r.7 h.6, rw r.8 h.7, rw (r.9, r.10, r.11) h.8, rw r.12 h.9)
{name}_loop keep (pointer xs) s origin p best mem {args} h done =
    let r = {name}_round s mem h.0 h.3 {args} in
    let t = recover (argv_test (some s)) s in
    let here : t.registers.pc ≡ {base+48} = rw (r.1, h.1, done.0) refl in
    let next = advance (some t) in
    let u = recover next t in
    let live : next ≡ some u = rw (here, r.4, w12) refl in
    let step : pointer_at keep {base} origin (wrap (p + 8))
        (larger_pointer (wrap (load 8 p mem)) best) mem (some u) =
        rw (here, r.4, w12) (refl, rw (r.2, h.1) refl, rw (r.3, h.1, h.2) refl,
            refl, rw r.5 h.4, rw r.6 h.5, rw r.7 h.6, rw r.8 h.7, rw (r.9, r.10, r.11) h.8, rw r.12 h.9) in
    rw (r.0, live) ({name}_loop keep xs u origin (wrap (p + 8))
        (larger_pointer (wrap (load 8 p mem)) best) mem {args} step done.1)
"""
    if name == "envp":
        proof += f"""

abbrev env_frame_saved : ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → Type 0
env_frame_saved begin last env x8 x1 x10 = (x8 ≡ begin) × (x1 ≡ last) × (x10 ≡ env)

pub scan_envp : (xs : Env) (state : Option Machine) (origin env last begin : ℕ) (mem : Bytes) →
{loads}
    env_ready origin env last begin mem state → terminated xs env mem →
    pointer_at (env_frame_saved begin last env) {base+68} origin (aux_address xs env)
        (highest xs env begin mem) mem (argv_walk xs state)
scan_envp xs none origin env last begin mem {args} h done = absurd h
scan_envp xs (some s) origin env last begin mem {args} h done =
    envp_loop (env_frame_saved begin last env) xs s origin env begin mem {args}
        (h.0, h.1, h.2, h.3, h.4, h.5, h.6, h.7, (h.8, h.9, h.10), h.11) done
"""
    return proof


def startup_objects(elf):
    """Require distinct bounds and settings objects in allocated writable BSS."""
    _, _, start, stop = layout_with_rela(elf)
    phoff, = struct.unpack_from("<Q", elf, 32)
    phnum, = struct.unpack_from("<H", elf, 56)
    rw, = [s for s in struct.iter_unpack("<IIQQQQQQ", elf[phoff:phoff + phnum * 56])
           if s[:2] == (1, 6)]
    sections, entries = symbol_entries(elf)
    objects = [(name, info, index, address, size) for name, info, index, address, size in entries
               if name in (b"_input_bounds", b"_settings")]

    def object_address(symbol, required):
        (_, info, index, address, size), = [row for row in objects if row[0] == symbol]
        if index >= len(sections):
            raise ValueError(f"invalid {symbol!r} section")
        section = sections[index]
        if (info != 0x11 or size != required or address % 8 or section[1:3] != (8, 3)
                or not section[3] <= address <= section[3] + section[5] - size
                or not rw[3] + rw[5] <= address <= rw[3] + rw[6] - size):
            raise ValueError(f"invalid {symbol!r} object")
        return address

    dest = object_address(b"_input_bounds", 48)
    settings = object_address(b"_settings", 0x10000080)
    if not (dest + 48 <= settings or settings + 0x10000080 <= dest):
        raise ValueError("overlapping startup objects")
    return dest, settings, start, stop


def object_controls(elf, objects):
    # Change ELF metadata alone, leaving the linked instructions intact.
    bounds, settings, _, _ = objects
    sections, _ = symbol_entries(elf)
    table, = [section for section in sections if section[1] == 2]
    data = elf[table[4]:table[4] + table[5]]
    offset, = [table[4] + 24 * i for i, row in enumerate(struct.iter_unpack("<IBBHQQ", data))
               if row[4:] == (settings, 0x10000080)]
    for field, value, message in ((16, 8, "invalid b'_settings' object"),
                                  (8, bounds - 0x10000080 + 8, "overlapping startup objects")):
        changed = bytearray(elf)
        struct.pack_into("<Q", changed, offset + field, value)
        try:
            startup_objects(changed)
        except ValueError as error:
            if str(error) != message:
                raise
        else:
            raise ValueError(f"accepted {message}")
        print(f"rejected {message}", flush=True)


def sysinfo_model(pc, settings):
    # Six instructions to call X28, thirteen to marshal arguments, 29
    # unequal comparisons and branches, then CMP, B.NE, MOV, B.
    steps = 6 + 13 + 2 * 29 + 4
    run = "advance (" * steps + "state" + ")" * steps
    return f"""
abbrev sysinfo_run : Option Machine → Option Machine
sysinfo_run state = {run}

pub sysinfo_request : (s initial : Machine) (arg last extra origin env aux : ℕ) →
    s.registers.pc ≡ {pc+1424} → reg s.registers 28 ≡ {pc+80} →
    s.bytes ≡ bounds_bytes arg last extra origin env aux (installed initial).bytes →
    let result = sysinfo_run (some s) in
    let v = recover result s in
    (result ≡ some v) × (v.registers.pc ≡ {pc+852})
    × (load 4 v.registers.pc v.bytes ≡ 0xd4000001)
    × (reg v.registers 0 ≡ {settings}) × (reg v.registers 8 ≡ 179)
    × (reg v.registers 30 ≡ {pc+1452}) × (v.bytes ≡ s.bytes)
    × (reg v.registers 27 ≡ reg s.registers 27)
    × (reg v.registers 28 ≡ {pc+80}) × (reg v.registers 7 ≡ {settings})
    × (reg v.registers 21 ≡ reg s.registers 4) × (reg v.registers 22 ≡ reg s.registers 5)
unfolding load stored decode decode_more decode_richer
sysinfo_request s initial arg last extra origin env aux pos table memory =
    rw (pos, memory, table) (refl, refl, refl, refl, refl, refl, refl, refl, table, refl, grind_qf only (zero-bit_or (reg s.registers 4)), grind_qf only (zero-bit_or (reg s.registers 5)))
"""


def sysinfo_reply_model(pc, settings):
    run = "advance (" * 11 + "state" + ")" * 11
    return f"""
abbrev response_bytes : Bytes → Bytes → Bytes
response_bytes buf mem = λ p.
    cond (leb {settings} p && ltb p {settings+112}) (buf p) (mem p)

abbrev reply : ℕ → Bytes → Machine → Machine
reply status buf s = record s {{
    registers = with_pc (wrap (s.registers.pc + 4)) (with_reg 0 status s.registers);
    bytes = response_bytes buf s.bytes;
}}

abbrev resume_run : Option Machine → Option Machine
resume_run state = {run}

pub resume_loads : (s initial : Machine) (arg last extra origin env aux status : ℕ) (buf : Bytes) →
    s.registers.pc ≡ {pc+852} → reg s.registers 30 ≡ {pc+1452} →
    reg s.registers 7 ≡ {settings} →
    s.bytes ≡ bounds_bytes arg last extra origin env aux (installed initial).bytes →
    let result = resume_run (some (reply status buf s)) in
    let v = recover result s in
    (result ≡ some v) × (v.registers.pc ≡ {pc+1464})
    × (reg v.registers 13 ≡ 8388608)
    × (reg v.registers 14 ≡ wrap (load 8 {settings+32} buf))
    × (reg v.registers 0 ≡ wrap (load 8 {settings+64} buf))
    × (v.bytes ≡ response_bytes buf s.bytes)
    × (reg v.registers 27 ≡ reg s.registers 27)
    × (reg v.registers 28 ≡ reg s.registers 28)
    × (reg v.registers 4 ≡ reg s.registers 21) × (reg v.registers 5 ≡ reg s.registers 22)
unfolding load stored decode decode_more decode_richer
resume_loads s initial arg last extra origin env aux status buf pos link ptr memory =
    rw (pos, memory, link, ptr) (refl, refl, refl, refl, refl, refl, refl, refl, grind_qf only (zero-bit_or (reg s.registers 21)), grind_qf only (zero-bit_or (reg s.registers 22)))
"""


def clamp_model(pc):
    run = "advance (" * 14 + "state" + ")" * 14
    return f"""
abbrev clamp_run : Option Machine → Option Machine
clamp_run state = {run}

abbrev memory_target : ℕ → ℕ → ℕ → ℕ
memory_target ram swap floor =
    let total = wrap (ram + swap) in
    let raised = cond (ltb total floor) floor total in
    cond (ltb 0x1551154542aa raised) 0x1551154542aa raised

pub clamp_memory : (s initial : Machine) (arg last extra origin env aux : ℕ) (buf : Bytes) →
    s.registers.pc ≡ {pc+1464} →
    s.bytes ≡ response_bytes buf (bounds_bytes arg last extra origin env aux (installed initial).bytes) →
    let result = clamp_run (some s) in
    let v = recover result s in
    (result ≡ some v) × (v.registers.pc ≡ {pc+1520})
    × (reg v.registers 14 ≡ memory_target (reg s.registers 14) (reg s.registers 0) (reg s.registers 13))
    × (v.bytes ≡ s.bytes) × (reg v.registers 27 ≡ reg s.registers 27)
    × (reg v.registers 28 ≡ reg s.registers 28)
    × (reg v.registers 13 ≡ reg s.registers 13)
    × (reg v.registers 4 ≡ reg s.registers 4) × (reg v.registers 5 ≡ reg s.registers 5)
unfolding load stored decode decode_more decode_richer
clamp_memory s initial arg last extra origin env aux buf pos memory =
    rw (pos, memory, zero-bit_or (reg s.registers 0), zero-bit_or (reg s.registers 13))
        (refl, refl, grind_qf only, refl, refl, refl, refl, refl, refl)
"""


def rlimit_model(pc, settings):
    # Seven instructions to BLR, thirteen moves/flags, 28 skipped
    # requests and the four instructions selecting Linux getrlimit.
    steps = 7 + 13 + 2 * 28 + 4
    run = "advance (" * steps + "state" + ")" * steps
    return f"""
abbrev rlimit_run : Option Machine → Option Machine
rlimit_run state = {run}

pub rlimit_request : (s initial : Machine) (arg last extra origin env aux : ℕ) (buf : Bytes) →
    s.registers.pc ≡ {pc+1520} → reg s.registers 28 ≡ {pc+80} →
    s.bytes ≡ response_bytes buf (bounds_bytes arg last extra origin env aux (installed initial).bytes) →
    let result = rlimit_run (some s) in
    let v = recover result s in
    (result ≡ some v) × (v.registers.pc ≡ {pc+852})
    × (load 4 v.registers.pc v.bytes ≡ 0xd4000001)
    × (reg v.registers 0 ≡ 3) × (reg v.registers 1 ≡ {settings})
    × (reg v.registers 8 ≡ 163) × (reg v.registers 30 ≡ {pc+1552})
    × (reg v.registers 6 ≡ {settings}) × (v.bytes ≡ s.bytes)
    × (reg v.registers 27 ≡ reg s.registers 27) × (reg v.registers 28 ≡ {pc+80})
    × (reg v.registers 13 ≡ reg s.registers 13) × (reg v.registers 14 ≡ reg s.registers 14)
    × (reg v.registers 21 ≡ reg s.registers 4) × (reg v.registers 22 ≡ reg s.registers 5)
unfolding load stored decode decode_more decode_richer
rlimit_request s initial arg last extra origin env aux buf pos table memory =
    rw (pos, memory, table)
        (refl, refl, refl, refl, refl, refl, refl, refl, refl, refl, table, refl, refl, grind_qf only (zero-bit_or (reg s.registers 4)), grind_qf only (zero-bit_or (reg s.registers 5)))
"""


def rlimit_reply_model(pc, settings):
    run = "advance (" * 9 + "state" + ")" * 9
    return f"""
abbrev limit_bytes : Bytes → Bytes → Bytes
limit_bytes out mem = λ p.
    cond (leb {settings} p && ltb p {settings+16}) (out p) (mem p)

abbrev limit_reply : ℕ → Bytes → Machine → Machine
limit_reply status out s = record s {{
    registers = with_pc (wrap (s.registers.pc + 4)) (with_reg 0 status s.registers);
    bytes = limit_bytes out s.bytes;
}}

abbrev limit_load : Option Machine → Option Machine
limit_load state = {run}

pub resume_limit : (s initial : Machine) (arg last extra origin env aux status : ℕ) (buf out : Bytes) →
    s.registers.pc ≡ {pc+852} → reg s.registers 30 ≡ {pc+1552} →
    reg s.registers 6 ≡ {settings} →
    s.bytes ≡ response_bytes buf (bounds_bytes arg last extra origin env aux (installed initial).bytes) →
    let result = limit_load (some (limit_reply status out s)) in
    let v = recover result s in
    (result ≡ some v) × (v.registers.pc ≡ {pc+1556})
    × (reg v.registers 12 ≡ wrap (load 8 {settings} out))
    × (reg v.registers 0 ≡ wrap status)
    × (v.bytes ≡ limit_bytes out s.bytes)
    × (reg v.registers 27 ≡ reg s.registers 27) × (reg v.registers 28 ≡ reg s.registers 28)
    × (reg v.registers 13 ≡ reg s.registers 13) × (reg v.registers 14 ≡ reg s.registers 14)
    × (reg v.registers 4 ≡ reg s.registers 21) × (reg v.registers 5 ≡ reg s.registers 22)
unfolding load stored decode decode_more decode_richer
resume_limit s initial arg last extra origin env aux status buf out pos link ptr memory =
    rw (pos, memory, link, ptr) (refl, refl, refl, refl, refl, refl, refl, refl, refl, grind_qf only (zero-bit_or (reg s.registers 21)), grind_qf only (zero-bit_or (reg s.registers 22)))
"""


def stack_choice_model(pc):
    run = "advance (" * 13 + "state" + ")" * 13
    return f"""
abbrev stack_run : Option Machine → Option Machine
stack_run state = {run}

abbrev soft_limit : ℕ → ℕ → ℕ → ℕ
soft_limit status soft fallback = cond (leb (2 ^ 63) status) fallback soft

abbrev selected : ℕ → ℕ → ℕ
selected soft target = cond (ltb target soft) target soft

abbrev aligned : ℕ → ℕ
aligned size = size / 16384 * 16384

pub stack_choice : (s initial : Machine) (arg last extra origin env aux : ℕ) (buf out : Bytes) →
    s.registers.pc ≡ {pc+1556} →
    s.bytes ≡ limit_bytes out (response_bytes buf
        (bounds_bytes arg last extra origin env aux (installed initial).bytes)) →
    let result = stack_run (some s) in
    let v = recover result s in
    let soft = soft_limit (reg s.registers 0) (reg s.registers 12) (reg s.registers 13) in
    let target = reg s.registers 14 in
    (result ≡ some v) × (v.registers.pc ≡ {pc+1608})
    × (reg v.registers 12 ≡ selected soft target)
    × (reg v.registers 14 ≡ cond (ltb target soft) (reg s.registers 13) soft)
    × (reg v.registers 6 ≡ aligned (selected soft target))
    × (v.bytes ≡ s.bytes)
    × (reg v.registers 27 ≡ reg s.registers 27) × (reg v.registers 28 ≡ reg s.registers 28)
    × (reg v.registers 4 ≡ reg s.registers 4) × (reg v.registers 5 ≡ reg s.registers 5)
    × (reg v.registers 13 ≡ reg s.registers 13)
unfolding load stored decode decode_more decode_richer
stack_choice s initial arg last extra origin env aux buf out pos memory =
    let soft = soft_limit (reg s.registers 0) (reg s.registers 12) (reg s.registers 13) in
    rw (pos, memory, zero-bit_or (reg s.registers 14))
        (refl, refl, grind_qf only,
         grind_qf only (zero-bit_or (selected soft (reg s.registers 14))),
         grind_qf only (zero-bit_or (selected soft (reg s.registers 14))), refl, refl, refl, refl, refl, refl)
"""


def signal_model(pc):
    # Five setup instructions including BLR, thirteen adapter moves,
    # 22 skipped syscall numbers, then CMP/B.NE/MOV/B.
    steps = 5 + 13 + 2 * 22 + 4
    run = "advance (" * steps + "state" + ")" * steps
    return f"""
abbrev signal_run : Option Machine → Option Machine
signal_run state = {run}

abbrev signal_at : Machine → Option Machine → Type 0
signal_at s state = elim state [
    none ↦ ⊥
    | some v ↦ (v.registers.pc ≡ {pc+852})
        × (load 4 v.registers.pc v.bytes ≡ 0xd4000001)
        × (reg v.registers 0 ≡ 3) × (reg v.registers 1 ≡ reg s.registers 6)
        × (reg v.registers 2 ≡ 0) × (reg v.registers 3 ≡ 8)
        × (reg v.registers 8 ≡ 135) × (reg v.registers 30 ≡ {pc+1724})
        × (v.bytes ≡ s.bytes) × (reg v.registers 27 ≡ reg s.registers 27)
        × (reg v.registers 28 ≡ {pc+80})
        × (reg v.registers 12 ≡ reg s.registers 12)
        × (reg v.registers 13 ≡ reg s.registers 13)
        × (reg v.registers 14 ≡ reg s.registers 14)
        × (reg v.registers 21 ≡ reg s.registers 4)
        × (reg v.registers 22 ≡ reg s.registers 5)
        × (reg v.registers 20 ≡ reg s.registers 3)
]

pub signal_request : (s initial : Machine) (arg last extra origin env aux : ℕ) (buf out : Bytes) →
    s.registers.pc ≡ {pc+1704} → reg s.registers 28 ≡ {pc+80} →
    s.bytes ≡ limit_bytes out (response_bytes buf
        (bounds_bytes arg last extra origin env aux (installed initial).bytes)) →
    signal_at s (signal_run (some s))
unfolding load stored decode decode_more decode_richer
signal_request s initial arg last extra origin env aux buf out pos table memory =
    rw (pos, memory, table)
        (refl, refl, refl, grind_qf only (zero-bit_or (reg s.registers 6)),
         refl, refl, refl, refl, refl, refl, table, refl, refl, refl,
         grind_qf only (zero-bit_or (reg s.registers 4)), grind_qf only (zero-bit_or (reg s.registers 5)),
         grind_qf only (zero-bit_or (reg s.registers 3)))
"""


def retry_bound_model():
    # First failure caps at 8 MiB. Ten more halvings leave at most
    # 8192 bytes, strictly below the 16 KiB alignment quantum.
    size = "candidate"
    bound = "retry_cap candidate"
    for i in range(11):
        if i:
            bound = f"retry_half ({size}) {8388608 >> (i - 1)} ({bound})"
        size = f"smaller ({size})"
    return f"""
abbrev smaller : ℕ → ℕ
smaller n = selected (n / 2) 8388608

pub retry_cap : (n : ℕ) → leb (smaller n) 8388608 ≡ true
retry_cap n = grind_qf only

pub retry_half : (n bound : ℕ) → leb n bound ≡ true → leb (smaller n) (bound / 2) ≡ true
retry_half n bound h = grind_qf only (h)

pub retry_zero : (n : ℕ) → leb n 8192 ≡ true → aligned n ≡ 0
retry_zero n h = grind_qf only (h)

pub retry_exhausted : (candidate top sp : ℕ) →
    leb (stack_need (stack_base top 0)) sp ≡ false →
    leb (stack_need (stack_base top (aligned ({size})))) sp ≡ false
retry_exhausted candidate top sp short =
    rw (retry_zero ({size}) ({bound})) short
"""


def probe_model(pc):
    # Eight adapter instructions through RET, MOVN, CMP and B.NE.
    resume = "advance (" * 11 + "state" + ")" * 11
    retry = "advance (" * 11 + "state" + ")" * 11
    return f"""
abbrev probe_reply : ℕ → Machine → Machine
probe_reply status s = record s {{
    registers = with_pc (wrap (s.registers.pc + 4)) (with_reg 0 status s.registers);
}}

abbrev probe_run : Option Machine → Option Machine
probe_run state = {resume}

abbrev probe_ok : ℕ → Bool
probe_ok status = eqb (wrap status) (2 ^ 64 - 22)

pub resume_probe : (s initial : Machine) (arg last extra origin env aux status : ℕ) (buf out : Bytes) →
    s.registers.pc ≡ {pc+852} → reg s.registers 30 ≡ {pc+1724} →
    s.bytes ≡ limit_bytes out (response_bytes buf
        (bounds_bytes arg last extra origin env aux (installed initial).bytes)) →
    let result = probe_run (some (probe_reply status s)) in
    let v = recover result s in
    (result ≡ some v) × (v.registers.pc ≡ cond (probe_ok status) {pc+1736} {pc+1756})
    × (v.bytes ≡ s.bytes) × (reg v.registers 12 ≡ reg s.registers 12)
    × (reg v.registers 13 ≡ reg s.registers 13) × (reg v.registers 14 ≡ reg s.registers 14)
    × (reg v.registers 4 ≡ reg s.registers 21) × (reg v.registers 5 ≡ reg s.registers 22)
    × (reg v.registers 27 ≡ reg s.registers 27) × (reg v.registers 28 ≡ reg s.registers 28)
    × (reg v.registers 3 ≡ reg s.registers 20)
unfolding load stored decode decode_more decode_richer
resume_probe s initial arg last extra origin env aux status buf out pos link memory =
    rw (pos, memory, link) (refl, grind_qf only, refl, refl, refl, refl,
        grind_qf only (zero-bit_or (reg s.registers 21)), grind_qf only (zero-bit_or (reg s.registers 22)),
        refl, refl, grind_qf only (zero-bit_or (reg s.registers 20)))

abbrev retry_run : Option Machine → Option Machine
retry_run state = {retry}

pub retry_stack : (s initial : Machine) (arg last extra origin env aux : ℕ) (buf out : Bytes) →
    s.registers.pc ≡ {pc+1756} →
    s.bytes ≡ limit_bytes out (response_bytes buf
        (bounds_bytes arg last extra origin env aux (installed initial).bytes)) →
    let result = retry_run (some s) in
    let v = recover result s in
    let size = selected (reg s.registers 12 / 2) (reg s.registers 13) in
    (result ≡ some v) × (v.registers.pc ≡ {pc+1608})
    × (reg v.registers 12 ≡ size) × (reg v.registers 6 ≡ aligned size)
    × (v.bytes ≡ s.bytes) × (reg v.registers 13 ≡ reg s.registers 13)
    × (reg v.registers 14 ≡ reg s.registers 14)
    × (reg v.registers 4 ≡ reg s.registers 4) × (reg v.registers 5 ≡ reg s.registers 5)
    × (reg v.registers 27 ≡ reg s.registers 27) × (reg v.registers 28 ≡ reg s.registers 28)
unfolding load stored decode decode_more decode_richer
retry_stack s initial arg last extra origin env aux buf out pos memory =
    let size = selected (reg s.registers 12 / 2) (reg s.registers 13) in
    rw (pos, memory, zero-bit_or (reg s.registers 13))
        (refl, refl, grind_qf only, grind_qf only (zero-bit_or size),
         refl, refl, refl, refl, refl, refl, refl)

pub accept_stack : (s initial : Machine) (arg last extra origin env aux : ℕ) (buf out : Bytes) →
    s.registers.pc ≡ {pc+1736} →
    s.bytes ≡ limit_bytes out (response_bytes buf
        (bounds_bytes arg last extra origin env aux (installed initial).bytes)) →
    advance (some s) ≡ some (record s {{ registers = with_pc {pc+1796} s.registers }})
unfolding load stored decode decode_more decode_richer
accept_stack s initial arg last extra origin env aux buf out pos memory =
    rw (pos, memory) refl
"""


def relocation_model(pc):
    # Per-iteration instruction specification. The linked entry proof
    # supplies these fetches from the image, including the branch back.
    words = {
        1916: 0xAA0703F1, 1920: 0xEB1100DF, 1924: 0x540000C1, 1928: 0x1400001C,
        1948: 0xF84000C0, 1952: 0xF84100C1, 1956: 0xAA0303F1, 1960: 0xAB110000,
        1964: 0xD53B4210, 1968: 0xD2630210, 1972: 0xD51B4210, 1976: 0xAA0303F1,
        1980: 0xAB110021, 1984: 0xD53B4210, 1988: 0xD2630210, 1992: 0xD51B4210,
        1996: 0xF8000001, 2000: 0xD2800311, 2004: 0xAB1100C6, 2008: 0xD53B4210,
        2012: 0xD2630210, 2016: 0xD51B4210, 2020: 0x17FFFFE6,
    }
    code = "\n    × ".join(f"(load 4 {pc+k} mem ≡ {w:#x})" for k, w in words.items())
    preserve = ",\n     ".join(
        f"rw (before_word {pc+k} dst value mem (grind_qf only (safe))) h.{i}"
        for i, k in enumerate(words))
    put = "advance (" * 13 + "state" + ")" * 13
    bump = "advance (" * 9 + "state" + ")" * 9

    def fetch(offsets):
        return ", ".join(f"h.{list(words).index(i)}" for i in offsets)

    return f"""
pub before_byte : (a dst value : ℕ) (mem : Bytes) →
    ltb a dst ≡ true → stored 8 dst value mem a ≡ mem a
unfolding stored
before_byte a dst value mem safe = grind_qf only (safe)

pub before_word : (a dst value : ℕ) (mem : Bytes) →
    ltb (a + 3) dst ≡ true → load 4 a (stored 8 dst value mem) ≡ load 4 a mem
unfolding load
before_word a dst value mem safe =
    rw (before_byte a dst value mem (grind_qf only (safe)), before_byte (a + 1) dst value mem (grind_qf only (safe)),
        before_byte (a + 1 + 1) dst value mem (grind_qf only (safe)), before_byte (a + 1 + 1 + 1) dst value mem (grind_qf only (safe))) refl

abbrev rela_code : Bytes → Type 0
rela_code mem =
    {code}

pub keep_code : (dst value : ℕ) (mem : Bytes) →
    ltb {pc+2023} dst ≡ true → rela_code mem → rela_code (stored 8 dst value mem)
keep_code dst value mem safe h =
    ({preserve})

abbrev rela_put : Option Machine → Option Machine
rela_put state = {put}

abbrev rela_bump : Option Machine → Option Machine
rela_bump state = {bump}

abbrev rela_dest : ℕ → Bytes → ℕ
rela_dest p mem = wrap (load 8 p mem)

abbrev rela_value : ℕ → Bytes → ℕ
rela_value p mem = wrap (load 8 (wrap (p + 16)) mem)

abbrev rela_store : ℕ → Bytes → Bytes
rela_store p mem = stored 8 (rela_dest p mem) (rela_value p mem) mem

pub put_pointer : (s : Machine) (p : ℕ) (mem : Bytes) →
    s.registers.pc ≡ {pc+1948} → reg s.registers 3 ≡ 0 →
    reg s.registers 6 ≡ p → s.bytes ≡ mem → rela_code mem →
    let result = rela_put (some s) in
    let v = recover result s in
    (result ≡ some v) × (v.registers.pc ≡ {pc+2000})
    × (v.bytes ≡ rela_store p mem)
    × (reg v.registers 3 ≡ 0) × (reg v.registers 6 ≡ p)
    × (reg v.registers 7 ≡ reg s.registers 7)
    × (reg v.registers 12 ≡ reg s.registers 12) × (reg v.registers 13 ≡ reg s.registers 13)
    × (reg v.registers 27 ≡ reg s.registers 27) × (reg v.registers 28 ≡ reg s.registers 28)
unfolding decode decode_more decode_richer
put_pointer s p mem pos base cursor memory h =
    let a : wrap (p + 0) ≡ p = omega (cursor) in
    let d : wrap (wrap (wrap (wrap (load 8 p mem) + 0 + 0)) + 0) ≡ rela_dest p mem = omega in
    let x : wrap (wrap (wrap (load 8 (wrap (p + 16)) mem) + 0 + 0)) ≡ rela_value p mem = omega in
    rw (pos, memory, {fetch(range(1948, 2000, 4))}, base, cursor)
        (refl, refl, rw (a, d, x) refl, refl, refl, refl, refl, refl, refl, refl)

pub bump_pointer : (s : Machine) (p stop : ℕ) (mem : Bytes) →
    s.registers.pc ≡ {pc+2000} → reg s.registers 6 ≡ p →
    reg s.registers 7 ≡ stop → s.bytes ≡ mem → rela_code mem →
    let result = rela_bump (some s) in
    let v = recover result s in
    (result ≡ some v) × (v.registers.pc ≡ cond (eqb (wrap (p + 24)) stop) {pc+1928} {pc+1948})
    × (v.bytes ≡ mem) × (reg v.registers 3 ≡ reg s.registers 3)
    × (reg v.registers 6 ≡ wrap (p + 24)) × (reg v.registers 7 ≡ stop)
    × (reg v.registers 12 ≡ reg s.registers 12) × (reg v.registers 13 ≡ reg s.registers 13)
    × (reg v.registers 27 ≡ reg s.registers 27) × (reg v.registers 28 ≡ reg s.registers 28)
unfolding decode decode_more decode_richer
bump_pointer s p stop mem pos cursor end memory h =
    rw (pos, memory, {fetch([*range(2000, 2024, 4), 1916, 1920, 1924])},
        zero-bit_or (reg s.registers 7))
        (refl, grind_qf only (cursor, end), refl, refl, omega (cursor), end, refl, refl, refl, refl)
"""


def relocation_loop(pc):
    return f"""
abbrev same_text : Bytes → Bytes → Type 0
same_text src mem = (a : ℕ) → ltb a {pc+2024} ≡ true → mem a ≡ src a

pub stable_load : (a : ℕ) (src mem : Bytes) →
    ltb (a + 7) {pc+2024} ≡ true → same_text src mem → load 8 a mem ≡ load 8 a src
unfolding load
stable_load a src mem safe h =
    rw (h a (grind_qf only (safe)), h (a + 1) (grind_qf only (safe)),
        h (a + 1 + 1) (grind_qf only (safe)), h (a + 1 + 1 + 1) (grind_qf only (safe)),
        h (a + 1 + 1 + 1 + 1) (grind_qf only (safe)), h (a + 1 + 1 + 1 + 1 + 1) (grind_qf only (safe)),
        h (a + 1 + 1 + 1 + 1 + 1 + 1) (grind_qf only (safe)), h (a + 1 + 1 + 1 + 1 + 1 + 1 + 1) (grind_qf only (safe))) refl

abbrev rela_rows : Env → ℕ → ℕ → Bytes → Type 0
rela_rows sentinel p stop src = eqb p stop ≡ true
rela_rows (pointer xs) p stop src =
    (eqb p stop ≡ false) × (ltb (p + 23) {pc+2024} ≡ true)
    × (ltb {pc+2023} (rela_dest p src) ≡ true)
    × rela_rows xs (wrap (p + 24)) stop src

abbrev relocated : Env → ℕ → Bytes → Bytes → Bytes
relocated sentinel p src mem = mem
relocated (pointer xs) p src mem =
    relocated xs (wrap (p + 24)) src (stored 8 (rela_dest p src) (rela_value p src) mem)

abbrev rela_walk : Env → Option Machine → Option Machine
rela_walk sentinel state = advance state
rela_walk (pointer xs) state = rela_walk xs (rela_bump (rela_put state))

abbrev rela_frame : ℕ → ℕ → ℕ → ℕ → Bytes → Option Machine → Type 0
rela_frame p stop low size mem state = elim state [
    none ↦ ⊥
    | some v ↦ (v.registers.pc ≡ cond (eqb p stop) {pc+1928} {pc+1948})
      × (reg v.registers 3 ≡ 0) × (reg v.registers 6 ≡ p) × (reg v.registers 7 ≡ stop)
      × (v.bytes ≡ mem) × (reg v.registers 13 ≡ low)
      × (reg v.registers 12 ≡ size) × (reg v.registers 27 ≡ 0) × (reg v.registers 28 ≡ {pc+80})
]

abbrev rela_done : ℕ → ℕ → ℕ → Bytes → Option Machine → Type 0
rela_done stop low size mem state = elim state [
    none ↦ ⊥
    | some v ↦ (v.registers.pc ≡ {pc+2040})
      × (reg v.registers 3 ≡ 0) × (reg v.registers 6 ≡ stop) × (reg v.registers 7 ≡ stop)
      × (v.bytes ≡ mem) × (reg v.registers 13 ≡ low)
      × (reg v.registers 12 ≡ size) × (reg v.registers 27 ≡ 0) × (reg v.registers 28 ≡ {pc+80})
]

pub relocate : (xs : Env) (s : Machine) (p stop low size : ℕ) (src mem : Bytes) →
    rela_frame p stop low size mem (some s) → rela_rows xs p stop src →
    rela_code mem → same_text src mem →
    rela_done stop low size (relocated xs p src mem) (rela_walk xs (some s))
unfolding decode decode_more decode_richer
relocate sentinel s p stop low size src mem h done code same =
    let pos : s.registers.pc ≡ {pc+1928} = rw (h.0, done) refl in
    rw (pos, h.4, code.3) (refl, h.1, grind_qf only (h.2, done), h.3, refl, h.5, h.6, h.7, h.8)
relocate (pointer xs) s p stop low size src mem h rows code same =
    let r = put_pointer s p mem (rw (h.0, rows.0) refl) h.1 h.2 h.4 code in
    let v = recover (rela_put (some s)) s in
    let dst = rela_dest p src in
    let value = rela_value p src in
    let changed = stored 8 dst value mem in
    let dest : rela_dest p mem ≡ dst =
        rw (stable_load p src mem (grind_qf only (rows.1)) same) refl in
    let field : rela_value p mem ≡ value =
        rw (stable_load (wrap (p + 16)) src mem (grind_qf only (rows.1)) same) refl in
    let bytes : v.bytes ≡ changed = rw (r.2, dest, field) refl in
    let live = keep_code dst value mem rows.2 code in
    let stable : same_text src changed = λ a below.
        rw (before_byte a dst value mem (grind_qf only (below, rows.2))) (same a below) in
    let q = bump_pointer v p stop changed r.1 r.4 (rw r.5 h.3) bytes live in
    let w = recover (rela_bump (some v)) v in
    let step : rela_frame (wrap (p + 24)) stop low size changed (some w) =
        (q.1, rw q.3 r.3, q.4, q.5, q.2, rw (q.7, r.7) h.5,
         rw (q.6, r.6) h.6, rw (q.8, r.8) h.7, rw (q.9, r.9) h.8) in
    rw (r.0, q.0) (relocate xs w (wrap (p + 24)) stop low size src changed step rows.3 live stable)
"""


def settings_model(pc, settings, start, stop):
    # The four literal words are data. Each ADR/LDRSW/ADD/B skips one.
    record = "advance (" * 14 + "state" + ")" * 14
    markers = "advance (" * 15 + "state" + ")" * 15
    return f"""
abbrev settings_run : Option Machine → Option Machine
settings_run state = {record}

abbrev settings_bytes : ℕ → Bytes → Bytes
settings_bytes size mem = stored 8 {settings+16} size
    (stored 8 {settings+8} 268435456 (stored 8 {settings} {settings+128} mem))

pub record_settings : (s initial : Machine) (arg last extra origin env aux : ℕ) (buf out : Bytes) →
    s.registers.pc ≡ {pc+1796} →
    s.bytes ≡ limit_bytes out (response_bytes buf
        (bounds_bytes arg last extra origin env aux (installed initial).bytes)) →
    let result = settings_run (some s) in
    let v = recover result s in
    let size = selected (reg s.registers 12) (reg s.registers 14) in
    (result ≡ some v) × (v.registers.pc ≡ {pc+1856})
    × (reg v.registers 13 ≡ reg s.registers 3) × (reg v.registers 12 ≡ size)
    × (reg v.registers 7 ≡ {settings}) × (v.bytes ≡ settings_bytes (reg v.registers 12) s.bytes)
    × (reg v.registers 27 ≡ reg s.registers 27) × (reg v.registers 28 ≡ reg s.registers 28)
unfolding load stored decode decode_more decode_richer
record_settings s initial arg last extra origin env aux buf out pos memory =
    rw (pos, memory, zero-bit_or (reg s.registers 3), zero-bit_or (reg s.registers 14))
        (refl, refl, grind_qf only, grind_qf only, refl, refl, refl, refl)

abbrev markers_run : Option Machine → Option Machine
markers_run state = {markers}

pub load_markers : (s initial : Machine) (arg last extra origin env aux size : ℕ) (buf out : Bytes) →
    s.registers.pc ≡ {pc+1856} →
    s.bytes ≡ settings_bytes size (limit_bytes out (response_bytes buf
        (bounds_bytes arg last extra origin env aux (installed initial).bytes))) →
    let result = markers_run (some s) in
    let v = recover result s in
    (result ≡ some v) × (v.registers.pc ≡ {pc+ (1928 if start == stop else 1948)})
    × (reg v.registers 3 ≡ 0) × (reg v.registers 6 ≡ {start}) × (reg v.registers 7 ≡ {stop})
    × (v.bytes ≡ s.bytes) × (reg v.registers 13 ≡ reg s.registers 13)
    × (reg v.registers 12 ≡ reg s.registers 12)
    × (reg v.registers 27 ≡ reg s.registers 27) × (reg v.registers 28 ≡ reg s.registers 28)
unfolding load stored decode decode_more decode_richer
load_markers s initial arg last extra origin env aux size buf out pos memory =
    rw (pos, memory) (refl, refl, refl, refl, refl, refl, refl, refl, refl, refl)
"""


def guard_model(pc):
    run = "advance (" * 19 + "state" + ")" * 19
    return f"""
abbrev guard_run : Option Machine → Option Machine
guard_run state = {run}

abbrev stack_base : ℕ → ℕ → ℕ
stack_base top size = wrap (top + (2 ^ 64 - size))

abbrev stack_need : ℕ → ℕ
stack_need base = wrap (base + 20512)

pub stack_guard : (s initial : Machine) (arg last extra origin env aux : ℕ) (buf out : Bytes) →
    s.registers.pc ≡ {pc+1608} →
    s.bytes ≡ limit_bytes out (response_bytes buf
        (bounds_bytes arg last extra origin env aux (installed initial).bytes)) →
    let result = guard_run (some s) in
    let v = recover result s in
    let base = stack_base (reg s.registers 5) (reg s.registers 6) in
    (result ≡ some v)
    × (v.registers.pc ≡ cond (leb (stack_need base) (reg s.registers 4)) {pc+1704} {pc+1684})
    × (reg v.registers 6 ≡ base) × (reg v.registers 3 ≡ wrap (base + 16384))
    × (reg v.registers 1 ≡ stack_need base) × (v.bytes ≡ s.bytes)
    × (reg v.registers 27 ≡ reg s.registers 27) × (reg v.registers 28 ≡ reg s.registers 28)
        × (reg v.registers 12 ≡ reg s.registers 12)
        × (reg v.registers 13 ≡ reg s.registers 13)
        × (reg v.registers 14 ≡ reg s.registers 14)
        × (reg v.registers 4 ≡ reg s.registers 4)
        × (reg v.registers 5 ≡ reg s.registers 5)
unfolding load stored decode decode_more decode_richer
stack_guard s initial arg last extra origin env aux buf out pos memory =
    let base = stack_base (reg s.registers 5) (reg s.registers 6) in
    rw (pos, memory, zero-bit_or (reg s.registers 5), zero-bit_or (reg s.registers 6),
        zero-bit_or (reg s.registers 4))
        (refl, grind_qf only, grind_qf only (zero-bit_or base), omega, omega, refl, refl, refl, refl, refl, refl, refl, refl)

pub reject_stack : (s initial : Machine) (arg last extra origin env aux : ℕ) (buf out : Bytes) →
    s.registers.pc ≡ {pc+1684} →
    s.bytes ≡ limit_bytes out (response_bytes buf
        (bounds_bytes arg last extra origin env aux (installed initial).bytes)) →
    advance (some s) ≡ some (record s {{ registers = with_pc {pc+3544} s.registers }})
unfolding load stored decode decode_more decode_richer
reject_stack s initial arg last extra origin env aux buf out pos memory =
    rw (pos, memory) refl
"""


def bounds_model(pc, dest):
    run = "advance (" * 14 + "state" + ")" * 14
    stores = "advance (" * 6 + "state" + ")" * 6
    return f"""
abbrev stack_limit : ℕ → ℕ
stack_limit p = (wrap (p + 33792) / 16384) * 16384

abbrev setup_bounds : Option Machine → Option Machine
setup_bounds state = {run}

abbrev bounds_bytes : ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → Bytes → Bytes
bounds_bytes arg last extra argv env aux mem =
    stored 8 {dest+40} aux (stored 8 {dest+32} env (stored 8 {dest+24} argv
        (stored 8 {dest+16} extra (stored 8 {dest+8} last (stored 8 {dest} arg mem)))))

abbrev save_bounds : Option Machine → Option Machine
save_bounds state = {stores}

pub bounds_address : (s initial : Machine) →
    s.registers.pc ≡ {pc+1340} → s.bytes ≡ (installed initial).bytes →
    let result = save_bounds (setup_bounds (some s)) in
    let v = recover result s in
    (result ≡ some v) × (v.registers.pc ≡ {pc+1424})
    × (reg v.registers 0 ≡ {dest})
    × (reg v.registers 5 ≡ stack_limit (reg s.registers 6))
    × (reg v.registers 6 ≡ stack_limit (reg s.registers 6))
    × (v.bytes ≡ bounds_bytes (reg s.registers 2) (reg s.registers 1)
         (reg s.registers 8) (reg s.registers 9) (reg s.registers 10) (reg s.registers 7) s.bytes)
    × (reg v.registers 1 ≡ reg s.registers 1)
    × (reg v.registers 2 ≡ reg s.registers 2)
    × (reg v.registers 7 ≡ reg s.registers 7)
    × (reg v.registers 8 ≡ reg s.registers 8)
    × (reg v.registers 9 ≡ reg s.registers 9)
    × (reg v.registers 10 ≡ reg s.registers 10)
    × (reg v.registers 27 ≡ reg s.registers 27)
    × (reg v.registers 28 ≡ reg s.registers 28)
    × (reg v.registers 4 ≡ reg s.registers 4)
unfolding load stored decode decode_more decode_richer
bounds_address s initial pos memory =
    rw (pos, memory)
        (refl, refl, refl, grind_qf only (zero-bit_or (stack_limit (reg s.registers 6))),
         omega, refl, refl, refl, refl, refl, refl, refl, refl, refl, refl)

"""


def bounds_controls(checker, entry, raw, runtime, objects):
    # Keep these checks independent of the earlier stack traversal lemmas.
    for offset, mask in ((1360, 0x20), (1396, 8), (1400, 3)):
        altered = bytearray(runtime)
        altered[offset - 992] ^= mask
        prefix, sep, _ = linked_startup(entry, START, raw, altered, objects).partition("abbrev sysinfo_run")
        if not sep:
            raise ValueError("missing startup proof boundary")
        LEAVES["expect_rejection"](checker, HEADER + GATE + prefix, GUARDED_COUNT + 10, "bounds_address")
        print(f"rejected changed bounds calculation or store at entry + {offset}", flush=True)


def sysinfo_control(checker, entry, raw, runtime, objects, offset, mask):
    veneer, body = bytearray(raw), bytearray(runtime)
    if offset < ENTRY_BYTES:
        veneer[offset] ^= mask
    else:
        body[offset - 992] ^= mask
    prefix, sep, _ = linked_startup(entry, START, veneer, body, objects).partition("abbrev response_bytes")
    if not sep:
        raise ValueError("missing adapter proof boundary")
    LEAVES["expect_rejection"](checker, HEADER + GATE + prefix, GUARDED_COUNT + 12, "sysinfo_request")
    print(f"rejected changed sysinfo path at entry + {offset}", flush=True)


def reply_controls(checker, entry, raw, runtime, objects):
    # Redirect RET, shift each field offset, then invert each CSEL condition.
    for offset, mask in ((884, 0x20), (1457, 1), (1461, 1), (1493, 0x10), (1517, 0x10)):
        veneer, body = bytearray(raw), bytearray(runtime)
        if offset < ENTRY_BYTES:
            veneer[offset] ^= mask
        else:
            body[offset - 992] ^= mask
        loads = offset < 1464
        boundary = "abbrev clamp_run" if loads else "abbrev rlimit_run"
        prefix, sep, _ = linked_startup(entry, START, veneer, body, objects).partition(boundary)
        if not sep:
            raise ValueError("missing reply proof boundary")
        LEAVES["expect_rejection"](checker, HEADER + GATE + prefix, GUARDED_COUNT + (16 if loads else 19),
                                   "resume_loads" if loads else "clamp_memory")
        print(f"rejected changed reply path at entry + {offset}", flush=True)


def limit_controls(checker, entry, raw, runtime, objects):
    # The first syscall skips this MOV. Check the second dispatch independently.
    groups = (
        ("abbrev limit_bytes", 21, "rlimit_request", ((636, 0x20), (1540, 8))),
        ("abbrev stack_run", 25, "resume_limit", ((1553, 0x80),)),
        ("abbrev guard_run", 30, "stack_choice",
         ((1565, 0x10), (1577, 0x10), (1585, 0x10), (1592, 0x20))),
    )
    stack_controls(checker, entry, raw, runtime, objects, groups)


def retry_bound_controls(checker, entry):
    # Isolate the arithmetic so the negative checks do not replay ELF fetches.
    choice = stack_choice_model(entry)
    guard = guard_model(entry)
    module = (HEADER + choice[choice.index("abbrev selected"):choice.index("pub stack_choice")]
              + guard[guard.index("abbrev stack_base"):guard.index("pub stack_guard")]
              + retry_bound_model())
    count = BASE_COUNT + 9
    LEAVES["check_module"](checker, module, count)
    for old, new, lemma in (("leb n 8192", "leb n 16384", "retry_zero"),
                            ("selected (n / 2) 8388608", "selected n 8388608", "retry_half")):
        if module.count(old) != 1:
            raise ValueError(f"missing unique retry control for {lemma}")
        LEAVES["expect_rejection"](checker, module.replace(old, new), count, lemma)
        print(f"rejected {new} in {lemma}", flush=True)


def guard_controls(checker, entry, raw, runtime, objects):
    # Save/restore across SVC, stack subtraction, allocation headroom,
    # unsigned branch (including equality), and the failure destination.
    groups = (
        ("abbrev response_bytes", 12, "sysinfo_request", ((96, 1),)),
        ("abbrev clamp_run", 16, "resume_loads", ((872, 0x20),)),
        ("pub reject_stack", 34, "stack_guard", ((1608, 0x20), (1644, 0x20), (1680, 1))),
        ("abbrev signal_run", 35, "reject_stack", ((1684, 1),)),
        ("abbrev probe_reply", 38, "signal_request", ((540, 0x20), (1704, 0x20), (1712, 0x20))),
        ("abbrev retry_run", 42, "resume_probe", ((1724, 0x20), (1732, 1))),
        ("pub accept_stack", 44, "retry_stack", ((1756, 0x20), (1773, 0x10), (1776, 1))),
        ("abbrev smaller", 45, "accept_stack", ((1736, 1),)),
        ("abbrev markers_run", 53, "record_settings", ((1809, 0x10), (1828, 8), (1832, 0x20), (1841, 1), (1853, 0x80))),
        ("abbrev argv_test", 55, "load_markers", ((1872, 8), (1892, 8), (1912, 8), (1924, 1))),
    )
    stack_controls(checker, entry, raw, runtime, objects, groups)


def stack_controls(checker, entry, raw, runtime, objects, groups):
    for boundary, count, lemma, changes in groups:
        for offset, mask in changes:
            veneer, body = bytearray(raw), bytearray(runtime)
            if offset < ENTRY_BYTES:
                veneer[offset] ^= mask
            else:
                body[offset - 992] ^= mask
            prefix, sep, _ = linked_startup(entry, START, veneer, body, objects).partition(boundary)
            if not sep:
                raise ValueError("missing stack proof boundary")
            LEAVES["expect_rejection"](checker, HEADER + GATE + prefix, GUARDED_COUNT + count, lemma)
            print(f"rejected changed stack path at entry + {offset} in {lemma}", flush=True)


def linked_startup(pc, start, raw, runtime, objects):
    """Compose live fetches at the compiler's unrelocated ELF entry."""
    dest, settings, start_rela, stop_rela = objects
    if len(raw) != ENTRY_BYTES or len(runtime) != RUNTIME_BYTES:
        raise ValueError("incomplete startup byte image")
    module = f"""
-- These are bytes sliced from the ELF, independent of the word specification.
abbrev installed : Machine → Machine
installed initial = record initial {{
    registers = record initial.registers {{ pc = {pc} }};
    bytes = λ p. let k = p - {pc} in
        cond (leb {pc} p && ltb k {len(raw)})
            (get_or [ {", ".join(map(str, raw))} ] k 0)
            (cond (leb {pc+992} p && ltb (p - {pc+992}) {len(runtime)})
                (get_or [ {", ".join(map(str, runtime))} ] (p - {pc+992}) 0) (initial.bytes p));
}}
""" + """
abbrev recover : Option Machine → Machine → Machine
recover state s = elim state [ none ↦ s | some u ↦ u ]

aux_live : (s : Machine) (p : ℕ) (state : Option Machine) →
    at_aux s p state →
    let u = recover state s in
    (state ≡ some u) × (u.registers.pc ≡ wrap (s.registers.pc + 8))
    × (reg u.registers 16 ≡ p) × (reg u.registers 27 ≡ 0)
    × (u.registers.sp ≡ s.registers.sp) × (u.bytes ≡ s.bytes)
aux_live s p none h = absurd h
aux_live s p (some u) h = (refl, h.0, h.1, h.2, h.3, h.4)

page_live : (s : Machine) (size : ℕ) (state : Option Machine) →
    found_page s size state →
    let u = recover state s in
    (state ≡ some u) × (u.registers.pc ≡ wrap (s.registers.pc + 16))
    × (reg u.registers 1 ≡ size) × (reg u.registers 27 ≡ reg s.registers 27)
    × (u.registers.sp ≡ s.registers.sp) × (u.bytes ≡ s.bytes)
page_live s size none h = absurd h
page_live s size (some u) h = (refl, h.0, h.1, h.2, h.3, h.4)
"""
    argv_loads = "\n".join(f"    load 4 {pc+992+4*i} s.bytes ≡ {word:#x} →" for i, word in enumerate(ARGV))
    argv_post = f"""    let v2 = recover ready u in
    (ready ≡ some v2) × (v2.registers.pc ≡ {pc+1016})
    × (reg v2.registers 3 ≡ wrap stack)
    × (reg v2.registers 7 ≡ wrap (stack + 8))
    × (reg v2.registers 9 ≡ wrap (stack + 8))
    × (reg v2.registers 2 ≡ wrap (load 8 (wrap (stack + 8)) mem))
    × (reg v2.registers 6 ≡ 0)
    × (reg v2.registers 27 ≡ 0)
    × (reg v2.registers 28 ≡ {pc+80})
    × (v2.bytes ≡ mem) × (reg v2.registers 4 ≡ wrap stack)"""
    argv_run = "advance (" * len(ARGV) + "some u" + ")" * len(ARGV)
    module += f"""
pub argv_prefix : (u : Machine) (stack : ℕ) (mem : Bytes) →
    u.registers.pc ≡ {pc+992} → reg u.registers 4 ≡ wrap stack →
    reg u.registers 28 ≡ {pc+80} → reg u.registers 27 ≡ 0 → u.bytes ≡ mem →
{argv_loads.replace("s.bytes", "mem")}
    let ready = {argv_run} in
{argv_post}
unfolding decode decode_more decode_richer
argv_prefix u stack mem pos base table host memory w0 w1 w2 w3 w4 w5 =
    rw (pos, memory, w0, w1, w2, w3, w4, w5, base, zero-bit_or (wrap stack), table, host)
        (refl, refl, omega, omega, omega (zero-bit_or (wrap (wrap (wrap (wrap stack) + 8 + 0)))),
         grind_qf only, refl, refl, refl, refl, refl)
"""
    module += bounds_model(pc, dest) + sysinfo_model(pc, settings)
    module += sysinfo_reply_model(pc, settings) + clamp_model(pc)
    module += rlimit_model(pc, settings) + rlimit_reply_model(pc, settings) + stack_choice_model(pc)
    module += guard_model(pc) + signal_model(pc) + probe_model(pc) + retry_bound_model()
    module += settings_model(pc, settings, start_rela, stop_rela)
    module += pointer_model(pc) + pointer_loop(pc + 1016, "argv")
    module += string_model() + byte_loop(pc + 1088, "string")
    module += scan_string(pc) + pointer_loop(pc + 1156, "envp")
    module += byte_loop(pc + 1224, "env_string") + byte_loop(pc + 1284, "tail_string") + scan_tail(pc)
    module += f"""
abbrev bounds_at : ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → Bytes → Option Machine → Type 0
bounds_at origin aux limit extra last env mem state = elim state [
    none ↦ ⊥
    | some v ↦ (v.registers.pc ≡ {pc+1424})
      × (reg v.registers 0 ≡ {dest})
      × (reg v.registers 5 ≡ stack_limit limit)
      × (reg v.registers 6 ≡ stack_limit limit)
      × (v.bytes ≡ bounds_bytes (wrap (load 8 origin mem)) last extra origin env aux mem)
      × (reg v.registers 27 ≡ 0) × (reg v.registers 28 ≡ {pc+80})
      × (reg v.registers 4 ≡ stack_base origin 8)
]

abbrev sysinfo_at : ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → Bytes → Option Machine → Type 0
sysinfo_at limit origin aux extra last env mem state = elim state [
    none ↦ ⊥
    | some v ↦ (v.registers.pc ≡ {pc+852})
      × (load 4 v.registers.pc v.bytes ≡ 0xd4000001)
      × (reg v.registers 0 ≡ {settings}) × (reg v.registers 8 ≡ 179)
      × (reg v.registers 30 ≡ {pc+1452})
      × (v.bytes ≡ bounds_bytes (wrap (load 8 origin mem)) last extra origin env aux mem)
      × (reg v.registers 27 ≡ 0) × (reg v.registers 28 ≡ {pc+80}) × (reg v.registers 7 ≡ {settings})
      × (reg v.registers 21 ≡ stack_base origin 8) × (reg v.registers 22 ≡ stack_limit limit)
]

pub invoke_sysinfo : (initial : Machine) (state : Option Machine) (origin aux limit extra last env : ℕ) →
    let mem = (installed initial).bytes in
    bounds_at origin aux limit extra last env mem state →
    sysinfo_at limit origin aux extra last env mem (sysinfo_run state)
invoke_sysinfo initial none origin aux limit extra last env h = absurd h
invoke_sysinfo initial (some s) origin aux limit extra last env h =
    let r = sysinfo_request s initial (wrap (load 8 origin (installed initial).bytes))
        last extra origin env aux h.0 h.6 h.4 in
    rw r.0 (r.1, r.2, r.3, r.4, r.5, rw r.6 h.4, rw r.7 h.5, r.8, r.9, rw r.10 h.7, rw r.11 h.2)

abbrev after_reply : ℕ → Bytes → Option Machine → Option Machine
after_reply status buf none = none
after_reply status buf (some s) = clamp_run (resume_run (some (reply status buf s)))

abbrev budget_at : ℕ → ℕ → Bytes → Bytes → Option Machine → Type 0
budget_at limit origin buf mem state = elim state [
    none ↦ ⊥
    | some v ↦ (v.registers.pc ≡ {pc+1520})
      × (reg v.registers 14 ≡ memory_target (wrap (load 8 {settings+32} buf))
            (wrap (load 8 {settings+64} buf)) 8388608)
      × (v.bytes ≡ response_bytes buf mem)
      × (reg v.registers 27 ≡ 0) × (reg v.registers 28 ≡ {pc+80})
      × (reg v.registers 13 ≡ 8388608)
      × (reg v.registers 4 ≡ stack_base origin 8) × (reg v.registers 5 ≡ stack_limit limit)
]

pub finish_sysinfo : (initial : Machine) (state : Option Machine)
    (limit origin aux extra last env status : ℕ) (buf : Bytes) →
    let mem = (installed initial).bytes in
    sysinfo_at limit origin aux extra last env mem state →
    budget_at limit origin buf (bounds_bytes (wrap (load 8 origin mem)) last extra origin env aux mem)
        (after_reply status buf state)
finish_sysinfo initial none limit origin aux extra last env status buf h = absurd h
finish_sysinfo initial (some s) limit origin aux extra last env status buf h =
    let arg = wrap (load 8 origin (installed initial).bytes) in
    let r = resume_loads s initial arg last extra origin env aux status buf h.0 h.4 h.8 h.5 in
    let v = recover (resume_run (some (reply status buf s))) s in
    let bytes : v.bytes ≡ response_bytes buf (bounds_bytes arg last extra origin env aux
            (installed initial).bytes) = rw (r.5, h.5) refl in
    let t = clamp_memory v initial arg last extra origin env aux buf r.1 bytes in
    rw (r.0, t.0) (t.1, rw (t.2, r.3, r.4, r.2) refl, rw t.3 bytes,
        rw (t.4, r.6) h.6, rw (t.5, r.7) h.7, rw t.6 r.2,
        rw (t.7, r.8) h.9, rw (t.8, r.9) h.10)

abbrev stack_at : ℕ → ℕ → ℕ → ℕ → Bytes → Bytes → Bytes → Option Machine → Type 0
stack_at limit origin candidate cap buf out mem state =
    elim state [
        none ↦ ⊥
        | some v ↦ (v.registers.pc ≡ {pc+1608})
          × (reg v.registers 12 ≡ candidate)
          × (reg v.registers 14 ≡ cap)
          × (reg v.registers 6 ≡ aligned candidate)
          × (v.bytes ≡ limit_bytes out (response_bytes buf mem))
          × (reg v.registers 27 ≡ 0) × (reg v.registers 28 ≡ {pc+80})
          × (reg v.registers 4 ≡ stack_base origin 8) × (reg v.registers 5 ≡ stack_limit limit)
          × (reg v.registers 13 ≡ 8388608)
    ]

abbrev markers_at : ℕ → ℕ → Bytes → Option Machine → Type 0
markers_at low size mem state = elim state [
    none ↦ ⊥
    | some w ↦ (w.registers.pc ≡ {pc + (1928 if start_rela == stop_rela else 1948)})
        × (reg w.registers 3 ≡ 0) × (reg w.registers 6 ≡ {start_rela}) × (reg w.registers 7 ≡ {stop_rela})
        × (w.bytes ≡ settings_bytes size mem) × (reg w.registers 13 ≡ low)
        × (reg w.registers 12 ≡ size) × (reg w.registers 27 ≡ 0) × (reg w.registers 28 ≡ {pc+80})
]

pub launch_settings : (s initial : Machine) (arg last extra origin env aux : ℕ) (buf out : Bytes) →
    let mem = limit_bytes out (response_bytes buf
        (bounds_bytes arg last extra origin env aux (installed initial).bytes)) in
    s.registers.pc ≡ {pc+1796} → s.bytes ≡ mem →
    reg s.registers 27 ≡ 0 → reg s.registers 28 ≡ {pc+80} →
    markers_at (reg s.registers 3) (selected (reg s.registers 12) (reg s.registers 14))
        mem (markers_run (settings_run (some s)))
launch_settings s initial arg last extra origin env aux buf out pos memory host table =
    let size = selected (reg s.registers 12) (reg s.registers 14) in
    let t = record_settings s initial arg last extra origin env aux buf out pos memory in
    let v = recover (settings_run (some s)) s in
    let q = load_markers v initial arg last extra origin env aux size buf out t.1 (rw (t.5, t.3, memory) refl) in
    rw (t.0, q.0) (q.1, q.2, q.3, q.4, rw (q.5, t.5, t.3, memory) refl,
        rw q.6 t.2, rw q.7 t.3, rw (q.8, t.6) host, rw (q.9, t.7) table)

abbrev probe_at : ℕ → ℕ → ℕ → ℕ → Bytes → Bytes → Bytes → Machine → Option Machine → Type 0
probe_at limit origin candidate cap buf out mem s state = elim state [
    none ↦ ⊥
    | some u ↦ (status : ℕ) →
        let result = probe_run (some (probe_reply status u)) in
        let v = recover result u in
        let retry = retry_run (some v) in
        let size = smaller candidate in
        (result ≡ some v) × (v.registers.pc ≡ cond (probe_ok status) {pc+1736} {pc+1756})
        × (v.bytes ≡ s.bytes) × (reg v.registers 3 ≡ reg s.registers 3)
        × (reg v.registers 12 ≡ reg s.registers 12) × (reg v.registers 14 ≡ reg s.registers 14)
        × (reg v.registers 27 ≡ reg s.registers 27) × (reg v.registers 28 ≡ {pc+80})
        × (probe_ok status ≡ true →
            (advance (some v) ≡ some (record v {{ registers = with_pc {pc+1796} v.registers }}))
            × (markers_at (reg s.registers 3) (selected candidate cap) (limit_bytes out (response_bytes buf mem))
                (markers_run (settings_run (advance (some v))))) )
        × (probe_ok status ≡ false →
            stack_at limit origin size cap buf out mem retry)
]

pub finish_probe : (s initial : Machine) (state : Option Machine)
    (limit arg last extra origin env aux candidate cap : ℕ) (buf out : Bytes) →
    let mem = bounds_bytes arg last extra origin env aux (installed initial).bytes in
    s.bytes ≡ limit_bytes out (response_bytes buf mem) →
    reg s.registers 12 ≡ candidate → reg s.registers 13 ≡ 8388608 →
    reg s.registers 14 ≡ cap → reg s.registers 27 ≡ 0 →
    reg s.registers 4 ≡ stack_base origin 8 → reg s.registers 5 ≡ stack_limit limit →
    signal_at s state → probe_at limit origin candidate cap buf out mem s state
finish_probe s initial none limit arg last extra origin env aux candidate cap buf out memory size fallback bound host sp top h = absurd h
finish_probe s initial (some u) limit arg last extra origin env aux candidate cap buf out memory size fallback bound host sp top h =
    λ status.
    let r = resume_probe u initial arg last extra origin env aux status buf out h.0 h.7 (rw h.8 memory) in
    let v = recover (probe_run (some (probe_reply status u))) u in
    (r.0, r.1, rw r.2 h.8, rw r.10 h.16, rw r.3 h.11, rw r.5 h.13, rw r.8 h.9, rw r.9 h.10,
     λ ok.
        let step = accept_stack v initial arg last extra origin env aux buf out
            (rw (r.1, ok) refl) (rw (r.2, h.8) memory) in
        let next = record v {{ registers = with_pc {pc+1796} v.registers }} in
        let q = launch_settings next initial arg last extra origin env aux buf out refl
            (rw (r.2, h.8) memory) (rw (r.8, h.9) host) (rw r.9 h.10) in
        let low : reg v.registers 3 ≡ reg s.registers 3 = rw r.10 h.16 in
        let chosen : reg v.registers 12 ≡ candidate = rw (r.3, h.11) size in
        let capval : reg v.registers 14 ≡ cap = rw (r.5, h.13) bound in
        (step, rw (step, sym low, sym chosen, sym capval) q),
     λ again.
        let q = retry_stack v initial arg last extra origin env aux buf out
            (rw (r.1, again) refl) (rw (r.2, h.8) memory) in
        rw q.0 (q.1, rw (q.2, r.3, r.4, h.11, h.12, size, fallback) refl, rw (q.6, r.5, h.13) bound,
            rw (q.3, r.3, r.4, h.11, h.12, size, fallback) refl, rw (q.4, r.2, h.8) memory,
            rw (q.9, r.8, h.9) host, rw (q.10, r.9) h.10, rw (q.7, r.6, h.14) sp,
            rw (q.8, r.7, h.15) top, rw (q.5, r.4, h.12) fallback))


abbrev guarded_at : ℕ → ℕ → ℕ → ℕ → Bytes → Bytes → Bytes → Option Machine → Type 0
guarded_at limit origin candidate cap buf out mem state =
    let base = stack_base (stack_limit limit) (aligned candidate) in
    let fits = leb (stack_need base) (stack_base origin 8) in
    elim state [
        none ↦ ⊥
        | some v ↦ (v.registers.pc ≡ cond fits {pc+1704} {pc+1684})
          × (reg v.registers 6 ≡ base) × (reg v.registers 3 ≡ wrap (base + 16384))
          × (reg v.registers 1 ≡ stack_need base)
          × (v.bytes ≡ limit_bytes out (response_bytes buf mem))
          × (reg v.registers 27 ≡ 0) × (reg v.registers 28 ≡ {pc+80})
          × (reg v.registers 12 ≡ candidate) × (reg v.registers 13 ≡ 8388608)
          × (reg v.registers 14 ≡ cap)
          × (reg v.registers 4 ≡ stack_base origin 8) × (reg v.registers 5 ≡ stack_limit limit)
          × (fits ≡ true → (signal_at v (signal_run (some v))) × (probe_at limit origin candidate cap buf out mem v (signal_run (some v))))
          × (fits ≡ false → advance (some v) ≡ some (record v {{ registers = with_pc {pc+3544} v.registers }}))
    ]

pub follow_guard : (initial : Machine) (state : Option Machine)
    (limit arg last extra origin env aux candidate cap : ℕ) (buf out : Bytes) →
    let mem = bounds_bytes arg last extra origin env aux (installed initial).bytes in
    stack_at limit origin candidate cap buf out mem state →
    guarded_at limit origin candidate cap buf out mem (guard_run state)
follow_guard initial none limit arg last extra origin env aux candidate cap buf out h = absurd h
follow_guard initial (some s) limit arg last extra origin env aux candidate cap buf out h =
    let r = stack_guard s initial arg last extra origin env aux buf out h.0 h.4 in
    let v = recover (guard_run (some s)) s in
    rw r.0 (rw (r.1, h.8, h.3, h.7) refl,
        rw (r.2, h.8, h.3) refl, rw (r.3, h.8, h.3) refl, rw (r.4, h.8, h.3) refl,
        rw r.5 h.4, rw r.6 h.5, rw r.7 h.6,
        rw r.8 h.1, rw r.9 h.9, rw r.10 h.2, rw r.11 h.7, rw r.12 h.8,
        λ ok.
            let req = signal_request v initial arg last extra origin env aux buf out
                (rw (r.1, h.8, h.3, h.7, ok) refl) (rw r.7 h.6) (rw r.5 h.4) in
            (req, finish_probe v initial (signal_run (some v)) limit arg last extra origin env aux candidate cap buf out
                (rw r.5 h.4) (rw r.8 h.1) (rw r.9 h.9) (rw r.10 h.2) (rw r.6 h.5)
                (rw r.11 h.7) (rw r.12 h.8) req),
        λ short. reject_stack v initial arg last extra origin env aux buf out
            (rw (r.1, h.8, h.3, h.7, short) refl) (rw r.5 h.4))

abbrev limit_at : ℕ → ℕ → Bytes → Bytes → Option Machine → Type 0
limit_at limit origin buf mem state = elim state [
    none ↦ ⊥
    | some v ↦ (v.registers.pc ≡ {pc+852})
      × (load 4 v.registers.pc v.bytes ≡ 0xd4000001)
      × (reg v.registers 0 ≡ 3) × (reg v.registers 1 ≡ {settings})
      × (reg v.registers 8 ≡ 163) × (reg v.registers 30 ≡ {pc+1552})
      × (v.bytes ≡ response_bytes buf mem)
      × ((status : ℕ) (out : Bytes) →
            let soft = soft_limit (wrap status) (wrap (load 8 {settings} out)) 8388608 in
            let target = memory_target (wrap (load 8 {settings+32} buf))
                    (wrap (load 8 {settings+64} buf)) 8388608 in
            let chosen = stack_run (limit_load (some (limit_reply status out v))) in
            (stack_at limit origin (selected soft target) (cond (ltb target soft) 8388608 soft) buf out mem chosen)
            × (guarded_at limit origin (selected soft target) (cond (ltb target soft) 8388608 soft) buf out mem (guard_run chosen)))
]

pub finish_limit : (initial : Machine) (state : Option Machine)
    (limit arg last extra origin env aux : ℕ) (buf : Bytes) →
    let mem = bounds_bytes arg last extra origin env aux (installed initial).bytes in
    budget_at limit origin buf mem state → limit_at limit origin buf mem (rlimit_run state)
finish_limit initial none limit arg last extra origin env aux buf h = absurd h
finish_limit initial (some s) limit arg last extra origin env aux buf h =
    let r = rlimit_request s initial arg last extra origin env aux buf h.0 h.4 h.2 in
    let u = recover (rlimit_run (some s)) s in
    let mem = bounds_bytes arg last extra origin env aux (installed initial).bytes in
    let saved : u.bytes ≡ response_bytes buf mem = rw r.8 h.2 in
    rw r.0 (r.1, r.2, r.3, r.4, r.5, r.6, saved, λ status out.
        let t = resume_limit u initial arg last extra origin env aux status buf out r.1 r.6 r.7 saved in
        let v = recover (limit_load (some (limit_reply status out u))) u in
        let bytes : v.bytes ≡ limit_bytes out (response_bytes buf mem) = rw (t.4, saved) refl in
        let q = stack_choice v initial arg last extra origin env aux buf out t.1 bytes in
        let soft = soft_limit (wrap status) (wrap (load 8 {settings} out)) 8388608 in
        let target = memory_target (wrap (load 8 {settings+32} buf))
                (wrap (load 8 {settings+64} buf)) 8388608 in
        let chosen = stack_run (limit_load (some (limit_reply status out u))) in
        let stack : stack_at limit origin (selected soft target) (cond (ltb target soft) 8388608 soft) buf out mem chosen =
          rw (t.0, q.0) (q.1,
            rw (q.2, t.3, t.2, t.7, t.8, r.11, r.12, h.5, h.1) refl,
            rw (q.3, t.3, t.2, t.7, t.8, r.11, r.12, h.5, h.1) refl,
            rw (q.4, t.3, t.2, t.7, t.8, r.11, r.12, h.5, h.1) refl,
            rw q.5 bytes, rw (q.6, t.5, r.9) h.3, rw (q.7, t.6) r.10,
            rw (q.8, t.9, r.13) h.6, rw (q.9, t.10, r.14) h.7, rw (q.10, t.7, r.11) h.5) in
        (stack, follow_guard initial chosen limit arg last extra origin env aux (selected soft target) (cond (ltb target soft) 8388608 soft) buf out stack))

pub handoff : (initial : Machine) (state : Option Machine) (origin aux limit extra last env : ℕ) →
    let mem = (installed initial).bytes in
    pointer_at (env_frame_saved extra last env) {pc+1340} origin aux limit mem state →
    bounds_at origin aux limit extra last env mem (save_bounds (setup_bounds state))
handoff initial none origin aux limit extra last env h = absurd h
handoff initial (some s) origin aux limit extra last env h =
    let r = bounds_address s initial h.0 h.3 in
    rw r.0 (r.1, r.2, rw (r.3, h.2) refl, rw (r.4, h.2) refl,
        rw (r.5, h.4, h.8.1, h.8.0, h.5, h.8.2, h.1, h.3) refl,
        rw r.12 h.6, rw r.13 h.7, rw r.14 h.9)
"""
    for size, steps in ((4096, 5), (16384, 7), ("unsupported", 6)):
        reject = size == "unsupported"
        indices = [9, 10] + ([11, 12] if size == 16384 else []) + [17, 18, 19]
        if reject:
            indices = list(range(9, 17))
        loads = "\n".join(f"    load 4 {pc+4*i} s.bytes ≡ {start[i]:#x} →" for i in indices)
        names = [f"w{i}" for i in indices]
        run = "advance (" * steps + "some s" + ")" * steps
        if reject:
            module += f"""
pub runtime_unsupported : (s : Machine) (size : ℕ) →
    eqb size 4096 ≡ false → eqb size 16384 ≡ false →
    s.registers.pc ≡ {pc+36} → reg s.registers 1 ≡ size →
{loads}
    let result = {run} in
    let u = recover result s in
    (result ≡ some u) × (u.registers.pc ≡ {pc+60})
    × (reg u.registers 0 ≡ 126) × (reg u.registers 8 ≡ 94)
    × (load 4 u.registers.pc u.bytes ≡ 0xD4000001)
    × (load 4 (wrap (u.registers.pc + 4)) u.bytes ≡ 0xD4200000)
    × (u.bytes ≡ s.bytes)
unfolding decode decode_more decode_richer
runtime_unsupported s size small large pos value {" ".join(names)} =
    let a : eqb (wrap (wrap (reg s.registers 1) + (2 ^ 64 - 1 - 4096) + 1)) 0 ≡ false =
        grind_qf only (small, value) in
    let b : eqb (wrap (wrap (reg s.registers 1) + (2 ^ 64 - 1 - 16384) + 1)) 0 ≡ false =
        grind_qf only (large, value) in
    rw (pos, w9, w10, a, w11, w12, b, w13, w14)
        (refl, refl, refl, refl, w15, w16, refl)
"""
            condition = "(unsupported : ℕ) → eqb unsupported 4096 ≡ false → eqb unsupported 16384 ≡ false →"
            params = "unsupported small large "
            post = f"""    (result ≡ some u) × (u.registers.pc ≡ {pc+60})
    × (reg u.registers 0 ≡ 126) × (reg u.registers 8 ≡ 94)
    × (load 4 u.registers.pc u.bytes ≡ 0xD4000001)
    × (load 4 (wrap (u.registers.pc + 4)) u.bytes ≡ 0xD4200000)
    × (u.bytes ≡ s.bytes)"""
            conclude = "rw p.0 (end.0, end.1, end.2, end.3, end.4, end.5, rw (end.6, tm) refl)"
        else:
            condition = params = ""
            post = f"""    (result ≡ some u) × (u.registers.pc ≡ {pc+992})
    × (reg u.registers 4 ≡ wrap s.registers.sp)
    × (reg u.registers 28 ≡ {pc+80})
    × (reg u.registers 27 ≡ 0)
    × (u.bytes ≡ s.bytes)"""
            conclude = """rw p.0 (end.0, end.1, rw (end.2, p.4, a.4, h.2) refl, end.3,
        rw (end.4, p.3, a.3) refl, rw (end.5, tm) refl)"""
            module += f"""
pub runtime_{size} : (s : Machine) → s.registers.pc ≡ {pc+36} →
    reg s.registers 1 ≡ {size} →
{loads}
    let result = {run} in
    let u = recover result s in
    (result ≡ some u) × (u.registers.pc ≡ {pc+992})
    × (reg u.registers 4 ≡ wrap s.registers.sp)
    × (reg u.registers 28 ≡ {pc+80})
    × (reg u.registers 27 ≡ reg s.registers 27)
    × (u.bytes ≡ s.bytes)
unfolding decode decode_more decode_richer
runtime_{size} s pos size {" ".join(names)} =
    rw (pos, {", ".join(names[:2])}, size, {", ".join((names[2:4] + ["size"] if size == 16384 else []) + names[-3:])})
        (refl, refl, omega, refl, refl, refl)
"""
        fetches = [*range(9), *indices]
        required = "\n".join(f"    load 4 {pc+4*i} s.bytes ≡ {start[i]:#x} →" for i in fetches)
        context = f"""    let next = advance (advance (advance (some s))) in
    let env = recover next s in
    let aux = traverse xs next in
    let v = recover aux env in
    let located = search_page ys aux in
    let t = recover located v in
    let result = {"advance (" * steps}located{")" * steps} in
    let u = recover result t in"""
        module += f"""
pub boot_{size} : {condition} (xs : Env) (ys : Search) (s : Machine) →
    s.registers.pc ≡ {pc} →
{required}
    terminated xs (initial_env s) s.bytes →
    has_page ys (aux_address xs (initial_env s)) s.bytes {size} →
{context}
{post}
boot_{size} {params}xs ys s pos {" ".join(f"w{i}" for i in fetches)} term page_ok =
{context}
    let h = startup_env xs s (rw pos w0) (rw pos w1) (rw pos w2) (rw pos w3) (rw pos w4) term in
    let a = aux_live env (aux_address xs (initial_env s)) aux h.4 in
    let ap : v.registers.pc ≡ {pc+20} = rw (a.1, h.1, pos) refl in
    let am : v.bytes ≡ s.bytes = rw (a.5, h.3) refl in
    let found : found_page v {size} located =
        rw a.0 (find_page ys v {size} (rw ap refl)
            (rw (ap, am) w5) (rw (ap, am) w6) (rw (ap, am) w7) (rw (ap, am) w8)
            (rw (a.2, am) page_ok)) in
    let p = page_live v {size} located found in
    let tp : t.registers.pc ≡ {pc+36} = rw (p.1, ap) refl in
    let tm : t.bytes ≡ s.bytes = rw (p.5, am) refl in
    let end = runtime_{size} t {params}tp p.2 {" ".join(f"(rw tm {w})" for w in names)} in
    {conclude}
"""
        module += f"""
pub image_{size} : {condition} (xs : Env) (ys : Search) (initial : Machine) →
    let s = installed initial in
    terminated xs (initial_env s) s.bytes →
    has_page ys (aux_address xs (initial_env s)) s.bytes {size} →
{context}
{post}
unfolding load
image_{size} {params}xs ys initial =
    boot_{size} {params}xs ys (installed initial) refl {" ".join(["refl"] * len(fetches))}
"""
        if not reject:
            module += f"""
pub argv_{size} : (xs : Env) (ys : Search) (initial : Machine) →
    let s = installed initial in
    terminated xs (initial_env s) s.bytes →
    has_page ys (aux_address xs (initial_env s)) s.bytes {size} →
{context}
    let stack = s.registers.sp in
    let mem = s.bytes in
    let ready = {argv_run.replace("some u", "result")} in
{argv_post}
unfolding load
argv_{size} xs ys initial term page_ok =
    let s = installed initial in
{context}
    let r = image_{size} xs ys initial term page_ok in
    rw r.0 (argv_prefix u s.registers.sp s.bytes r.1 r.2 r.3 r.4 r.5 refl refl refl refl refl refl)

pub scan_{size} : (xs : Env) (ys : Search) (args : Env) (initial : Machine) →
    let s = installed initial in
    let origin = wrap (s.registers.sp + 8) in
    terminated xs (initial_env s) s.bytes →
    has_page ys (aux_address xs (initial_env s)) s.bytes {size} →
    terminated args origin s.bytes →
{context}
    let ready = {argv_run.replace("some u", "result")} in
    argv_at {pc+1084} origin (aux_address args origin) (highest args origin 0 s.bytes)
        s.bytes (argv_walk args ready)
unfolding load
scan_{size} xs ys args initial term page_ok arg_ok =
    let s = installed initial in
    let origin = wrap (s.registers.sp + 8) in
{context}
    let ready = {argv_run.replace("some u", "result")} in
    let v2 = recover ready u in
    let r = argv_{size} xs ys initial term page_ok in
    rw r.0 (argv_loop (λ x _ _. x ≡ x) args v2 origin origin 0 s.bytes {" ".join(["refl"] * len(SCAN))}
        (r.1, r.3, r.6, r.9, r.5, r.4, r.7, r.8, refl, omega (r.10)) arg_ok)

pub string_{size} : (xs : Env) (ys : Search) (args chars : Env) (initial : Machine) →
    let s = installed initial in
    let origin = wrap (s.registers.sp + 8) in
    let best = highest args origin 0 s.bytes in
    terminated xs (initial_env s) s.bytes →
    has_page ys (aux_address xs (initial_env s)) s.bytes {size} →
    terminated args origin s.bytes →
    nul chars best s.bytes →
{context}
    let ready = {argv_run.replace("some u", "result")} in
    string_at {pc+1144} origin (aux_address args origin)
        (wrap (best + pointer_count chars + 1)) best s.bytes
        (string_walk chars (advance (argv_walk args ready)))
unfolding load
string_{size} xs ys args chars initial term page_ok arg_ok str_ok =
    let s = installed initial in
    let origin = wrap (s.registers.sp + 8) in
{context}
    let ready = {argv_run.replace("some u", "result")} in
    begin_string chars (argv_walk args ready) origin (aux_address args origin)
        (highest args origin 0 s.bytes) s.bytes {" ".join(["refl"] * len(STRING))}
        (scan_{size} xs ys args initial term page_ok arg_ok) str_ok

pub environment_{size} : (xs : Env) (ys : Search) (args chars : Env) (initial : Machine) →
    let s = installed initial in
    let origin = wrap (s.registers.sp + 8) in
    let best = highest args origin 0 s.bytes in
    terminated xs (initial_env s) s.bytes →
    has_page ys (aux_address xs (initial_env s)) s.bytes {size} →
    terminated args origin s.bytes →
    nul chars best s.bytes →
    load 8 (wrap (wrap s.registers.sp + 0)) s.bytes ≡ pointer_count args →
{context}
    let ready = {argv_run.replace("some u", "result")} in
    let end = string_walk chars (advance (argv_walk args ready)) in
    env_ready origin (initial_env s) (wrap (best + pointer_count chars + 1)) best s.bytes
        (advance (advance (advance end)))
unfolding load
environment_{size} xs ys args chars initial term page_ok arg_ok str_ok count =
    let s = installed initial in
    let origin = wrap (s.registers.sp + 8) in
    let best = highest args origin 0 s.bytes in
{context}
    let ready = {argv_run.replace("some u", "result")} in
    let end = string_walk chars (advance (argv_walk args ready)) in
    let h = string_{size} xs ys args chars initial term page_ok arg_ok str_ok in
    env_setup end origin (initial_env s) (wrap (best + pointer_count chars + 1)) best
        s.bytes refl refl refl (rw (sym (argv_to_env s args count)) h)

pub auxiliary_{size} : (xs : Env) (ys : Search) (args chars : Env) (initial : Machine) →
    let s = installed initial in
    let origin = wrap (s.registers.sp + 8) in
    let best = highest args origin 0 s.bytes in
    let env_base = initial_env s in
    let last = wrap (best + pointer_count chars + 1) in
    terminated xs env_base s.bytes →
    has_page ys (aux_address xs env_base) s.bytes {size} →
    terminated args origin s.bytes →
    nul chars best s.bytes →
    load 8 (wrap (wrap s.registers.sp + 0)) s.bytes ≡ pointer_count args →
{context}
    let ready = {argv_run.replace("some u", "result")} in
    let end = string_walk chars (advance (argv_walk args ready)) in
    let start = advance (advance (advance end)) in
    pointer_at (env_frame_saved best last env_base) {pc+1224} origin (aux_address xs env_base)
        (highest xs env_base best s.bytes) s.bytes (argv_walk xs start)
unfolding load
auxiliary_{size} xs ys args chars initial term page_ok arg_ok str_ok count =
    let s = installed initial in
    let origin = wrap (s.registers.sp + 8) in
    let best = highest args origin 0 s.bytes in
{context}
    let ready = {argv_run.replace("some u", "result")} in
    let end = string_walk chars (advance (argv_walk args ready)) in
    let start = advance (advance (advance end)) in
    scan_envp xs start origin (initial_env s) (wrap (best + pointer_count chars + 1)) best
        s.bytes {" ".join(["refl"] * len(SCAN))}
        (environment_{size} xs ys args chars initial term page_ok arg_ok str_ok count) term

pub tail_{size} : (xs : Env) (ys : Search) (args chars first second : Env) (initial : Machine) →
    let s = installed initial in
    let origin = wrap (s.registers.sp + 8) in
    let best = highest args origin 0 s.bytes in
    let env_base = initial_env s in
    let last = wrap (best + pointer_count chars + 1) in
    let top = highest xs env_base best s.bytes in
    let next_string = wrap (top + pointer_count first + 1) in
    terminated xs env_base s.bytes →
    has_page ys (aux_address xs env_base) s.bytes {size} →
    terminated args origin s.bytes →
    nul chars best s.bytes →
    load 8 (wrap (wrap s.registers.sp + 0)) s.bytes ≡ pointer_count args →
    nul first top s.bytes →
    nul second next_string s.bytes →
{context}
    let ready = {argv_run.replace("some u", "result")} in
    let end = string_walk chars (advance (argv_walk args ready)) in
    let start = advance (advance (advance end)) in
    let saved = string_walk first (argv_walk xs start) in
    pointer_at (env_frame_saved next_string last env_base) {pc+1340} origin
        (aux_address xs env_base) (wrap (next_string + pointer_count second + 1))
        s.bytes (string_walk second (advance saved))
unfolding load
tail_{size} xs ys args chars first second initial term page_ok arg_ok str_ok count one two =
    let s = installed initial in
    let origin = wrap (s.registers.sp + 8) in
    let best = highest args origin 0 s.bytes in
    let env_base = initial_env s in
    let last = wrap (best + pointer_count chars + 1) in
    let top = highest xs env_base best s.bytes in
    let next_string = wrap (top + pointer_count first + 1) in
{context}
    let ready = {argv_run.replace("some u", "result")} in
    let end = string_walk chars (advance (argv_walk args ready)) in
    let start = advance (advance (advance end)) in
    let saved = string_walk first (argv_walk xs start) in
    let a = auxiliary_{size} xs ys args chars initial term page_ok arg_ok str_ok count in
    let b = walk_env_string first (argv_walk xs start) origin (aux_address xs env_base)
        top best last env_base s.bytes {" ".join(["refl"] * 10)} a one in
    walk_tail_string second saved origin (aux_address xs env_base)
        next_string best last env_base s.bytes {" ".join(["refl"] * 11)} b two

pub bounds_{size} : (xs : Env) (ys : Search) (args chars first second : Env) (initial : Machine) →
    let s = installed initial in
    let origin = wrap (s.registers.sp + 8) in
    let best = highest args origin 0 s.bytes in
    let env_base = initial_env s in
    let last = wrap (best + pointer_count chars + 1) in
    let top = highest xs env_base best s.bytes in
    let next_string = wrap (top + pointer_count first + 1) in
    terminated xs env_base s.bytes →
    has_page ys (aux_address xs env_base) s.bytes {size} →
    terminated args origin s.bytes →
    nul chars best s.bytes →
    load 8 (wrap (wrap s.registers.sp + 0)) s.bytes ≡ pointer_count args →
    nul first top s.bytes →
    nul second next_string s.bytes →
{context}
    let ready = {argv_run.replace("some u", "result")} in
    let end = string_walk chars (advance (argv_walk args ready)) in
    let start = advance (advance (advance end)) in
    let saved = string_walk first (argv_walk xs start) in
    let limit = wrap (next_string + pointer_count second + 1) in
    let state = save_bounds (setup_bounds (string_walk second (advance saved))) in
    (bounds_at origin (aux_address xs env_base) (wrap (next_string + pointer_count second + 1))
        next_string last env_base s.bytes state)
    × (sysinfo_at limit origin (aux_address xs env_base) next_string last env_base s.bytes (sysinfo_run state))
    × ((status : ℕ) (buf : Bytes) →
        let mem = bounds_bytes (wrap (load 8 origin s.bytes)) last next_string origin env_base
            (aux_address xs env_base) s.bytes in
        let ready = after_reply status buf (sysinfo_run state) in
        (budget_at limit origin buf mem ready) × (limit_at limit origin buf mem (rlimit_run ready)))
unfolding load
bounds_{size} xs ys args chars first second initial term page_ok arg_ok str_ok count one two =
    let s = installed initial in
    let origin = wrap (s.registers.sp + 8) in
    let best = highest args origin 0 s.bytes in
    let env_base = initial_env s in
    let last = wrap (best + pointer_count chars + 1) in
    let top = highest xs env_base best s.bytes in
    let next_string = wrap (top + pointer_count first + 1) in
{context}
    let ready = {argv_run.replace("some u", "result")} in
    let end = string_walk chars (advance (argv_walk args ready)) in
    let start = advance (advance (advance end)) in
    let saved = string_walk first (argv_walk xs start) in
    let limit = wrap (next_string + pointer_count second + 1) in
    let state = save_bounds (setup_bounds (string_walk second (advance saved))) in
    let h = handoff initial (string_walk second (advance saved)) origin (aux_address xs env_base)
        (wrap (next_string + pointer_count second + 1)) next_string last env_base
        (tail_{size} xs ys args chars first second initial term page_ok arg_ok str_ok count one two) in
    let request = invoke_sysinfo initial state origin (aux_address xs env_base)
        (wrap (next_string + pointer_count second + 1)) next_string last env_base h in
    (h, request, λ status buf.
        let budget = finish_sysinfo initial (sysinfo_run state) limit origin
            (aux_address xs env_base) next_string last env_base status buf request in
        (budget, finish_limit initial (after_reply status buf (sysinfo_run state)) limit
            (wrap (load 8 origin s.bytes)) last next_string origin env_base (aux_address xs env_base) buf budget))
"""
    return module + missing_page(pc, start)


def missing_page(pc, start):
    # Each iteration still takes four instructions. On AT_NULL the two
    # moves that set up exit_group replace the usual CMP and B.NE.
    tail = [5, 6, 7, 8, 13, 14, 15, 16]
    def loads(indices):
        return "\n".join(f"    load 4 {pc+4*i} s.bytes ≡ {start[i]:#x} →" for i in indices)

    def names(indices):
        return " ".join(f"w{i}" for i in indices)

    def reuse(mem):
        return " ".join(f"(rw {mem} w{i})" for i in tail)

    all_words = [*range(5), *tail]
    return f"""
abbrev no_page : Search → ℕ → Bytes → Type 0
no_page page_entry p mem = wrap (load 8 p mem) ≡ 0
no_page (skip rest) p mem =
    (eqb (wrap (load 8 p mem)) 0 ≡ false)
    × (eqb (wrap (load 8 p mem)) 6 ≡ false)
    × no_page rest (wrap (p + 16)) mem

abbrev halted : Bytes → Option Machine → Type 0
halted mem state = elim state [
    none ↦ ⊥
    | some u ↦ (u.registers.pc ≡ {pc+60})
      × (reg u.registers 0 ≡ 126) × (reg u.registers 8 ≡ 94)
      × (load 4 u.registers.pc u.bytes ≡ 0xD4000001)
      × (load 4 (wrap (u.registers.pc + 4)) u.bytes ≡ 0xD4200000)
      × (u.bytes ≡ mem)
]

halt_frame : (a b : Bytes) (state : Option Machine) →
    a ≡ b → halted a state → halted b state
halt_frame a b none eq h = absurd h
halt_frame a b (some u) eq h = (h.0, h.1, h.2, h.3, h.4, rw (h.5, eq) refl)

pub scan_missing : (xs : Search) (s : Machine) →
    s.registers.pc ≡ {pc+20} →
{loads(tail)}
    no_page xs (reg s.registers 16) s.bytes →
    halted s.bytes (search_page xs (some s))
unfolding decode decode_more decode_richer
scan_missing page_entry s pos {names(tail)} h =
    rw (pos, w5, w6, h, w13, w14) (refl, refl, refl, w15, w16, refl)
scan_missing (skip xs) s pos {names(tail)} h =
    let next = pair_step (some s) in
    let u = recover next s in
    let key = wrap (load 8 (reg s.registers 16) s.bytes) in
    let nz : eqb (wrap (wrap key + (2 ^ 64 - 1 - 6) + 1)) 0 ≡ false =
        grind_qf only (h.1) in
    let live : next ≡ some u = rw (pos, w5, w6, h.0, w7, w8) refl in
    let loop : u.registers.pc ≡ {pc+20} = rw (pos, w5, w6, h.0, w7, w8, nz) refl in
    let addr : reg u.registers 16 ≡ wrap (reg s.registers 16 + 16) =
        rw (pos, w5, w6, h.0, w7, w8) omega in
    let mem : u.bytes ≡ s.bytes = rw (pos, w5, w6, h.0, w7, w8) refl in
    let ih = scan_missing xs u loop {reuse("mem")} (rw (addr, mem) h.2) in
    rw live (halt_frame u.bytes s.bytes (search_page xs (some u)) mem ih)

pub boot_missing : (xs : Env) (ys : Search) (s : Machine) →
    s.registers.pc ≡ {pc} →
{loads(all_words)}
    terminated xs (initial_env s) s.bytes →
    no_page ys (aux_address xs (initial_env s)) s.bytes →
    halted s.bytes (search_page ys (traverse xs (advance (advance (advance (some s))))))
boot_missing xs ys s pos {names(all_words)} term absent =
    let next = advance (advance (advance (some s))) in
    let env = recover next s in
    let aux = traverse xs next in
    let v = recover aux env in
    let h = startup_env xs s (rw pos w0) (rw pos w1) (rw pos w2) (rw pos w3) (rw pos w4) term in
    let a = aux_live env (aux_address xs (initial_env s)) aux h.4 in
    let ap : v.registers.pc ≡ {pc+20} = rw (a.1, h.1, pos) refl in
    let am : v.bytes ≡ s.bytes = rw (a.5, h.3) refl in
    let done = scan_missing ys v ap {reuse("am")} (rw (a.2, am) absent) in
    rw a.0 (halt_frame v.bytes s.bytes (search_page ys (some v)) am done)

pub image_missing : (xs : Env) (ys : Search) (initial : Machine) →
    let s = installed initial in
    terminated xs (initial_env s) s.bytes →
    no_page ys (aux_address xs (initial_env s)) s.bytes →
    halted s.bytes (search_page ys (traverse xs (advance (advance (advance (some s))))))
unfolding load
image_missing xs ys initial =
    boot_missing xs ys (installed initial) refl {" ".join(["refl"] * len(all_words))}
"""


def gate(start):
    return f"""
-- One LDP and the AT_NULL test at the top of the auxiliary loop.
abbrev aux : Machine → ℕ → ℕ → Type 0
aux s a b =
  let p = reg s.registers 16 in
  let key = wrap (load 8 p s.bytes) in
  elim (decode a) [
    none ↦ (some s ≡ none)
    | some i ↦
      let t = execute i s in
      (is_predictable i ≡ true)
      × (access_of i s.registers ≡ some (reads p 16))
      × (t.registers.pc ≡ wrap (s.registers.pc + 4)) × (t.bytes ≡ s.bytes)
      × elim (decode b) [
          none ↦ (some t ≡ none)
          | some j ↦
            let u = execute j t in
            (is_predictable j ≡ true) × (access_of j t.registers ≡ none)
            × (u.bytes ≡ s.bytes) × (u.registers.sp ≡ s.registers.sp)
            × (reg u.registers 27 ≡ reg s.registers 27)
            × (reg u.registers 16 ≡ wrap (p + 16))
            × (reg u.registers 0 ≡ key)
            × (reg u.registers 1 ≡ wrap (load 8 (wrap (p + 8)) s.bytes))
            × (key ≡ 0 → u.registers.pc ≡ wrap (s.registers.pc + 32))
            × (eqb key 0 ≡ false → u.registers.pc ≡ wrap (s.registers.pc + 8))
        ]
  ]

pub scan_aux : (s : Machine) →
    load 4 s.registers.pc s.bytes ≡ 0x{start[5]:08X} →
    load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x{start[6]:08X} →
    aux s (load 4 s.registers.pc s.bytes) (load 4 (wrap (s.registers.pc + 4)) s.bytes)
unfolding decode decode_more decode_richer
scan_aux s a b = rw (a, b) (refl, refl, refl, refl,
    (refl, refl, refl, refl, refl, omega, refl, refl, λ done. rw done omega, λ more. rw more omega))

-- CMP and B.cond must preserve the next vector address, page value,
-- stack and host register. Both destinations are relative to CMP.
abbrev decision : Machine → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → Type 0
decision s a b r key match_pc other_pc =
  elim (decode a) [
    none ↦ (some s ≡ none)
    | some i ↦
      let t = execute i s in
      (is_predictable i ≡ true) × (access_of i s.registers ≡ none)
      × (t.registers.pc ≡ wrap (s.registers.pc + 4)) × (t.bytes ≡ s.bytes)
      × elim (decode b) [
          none ↦ (some t ≡ none)
          | some j ↦
            let u = execute j t in
            (is_predictable j ≡ true) × (access_of j t.registers ≡ none)
            × (u.bytes ≡ s.bytes) × (u.registers.sp ≡ s.registers.sp)
            × (reg u.registers 27 ≡ reg s.registers 27)
            × (reg u.registers 16 ≡ reg s.registers 16)
            × (reg u.registers 1 ≡ reg s.registers 1)
            × (reg s.registers r ≡ key → u.registers.pc ≡ wrap (s.registers.pc + match_pc))
            × (eqb (reg s.registers r) key ≡ false → u.registers.pc ≡ wrap (s.registers.pc + other_pc))
        ]
  ]


-- Three consecutive fetches. The only data access allowed is the
-- explicitly specified first one. The last instruction can branch.
abbrev triple : Machine → ℕ → ℕ → ℕ → Option Access → (Machine → Type 0) → Type 0
triple s a b c access post =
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
              (is_predictable i ≡ true) × (is_predictable j ≡ true) × (is_predictable k ≡ true)
              × (access_of i s.registers ≡ access) × (access_of j t.registers ≡ none)
              × (access_of k u.registers ≡ none)
              × (t.registers.pc ≡ wrap (s.registers.pc + 4)) × (t.bytes ≡ s.bytes)
              × (u.registers.pc ≡ wrap (s.registers.pc + 8)) × (u.bytes ≡ s.bytes)
              × (v.bytes ≡ s.bytes) × (v.registers.sp ≡ s.registers.sp)
              × (reg v.registers 27 ≡ reg s.registers 27) × post v
          ]
      ]
  ]

pub locate_env : (s : Machine) →
    let p = wrap (wrap s.registers.sp + 0) in
    load 4 s.registers.pc s.bytes ≡ 0x{start[0]:08X} →
    load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x{start[1]:08X} →
    load 4 (wrap (s.registers.pc + 8)) s.bytes ≡ 0x{start[2]:08X} →
    triple s (load 4 s.registers.pc s.bytes) (load 4 (wrap (s.registers.pc + 4)) s.bytes)
      (load 4 (wrap (s.registers.pc + 8)) s.bytes) (some (reads p 8))
      (λ v. (v.registers.pc ≡ wrap (s.registers.pc + 12))
        × (reg v.registers 16 ≡ wrap (p + 8 * load 8 p s.bytes + 16)))
unfolding decode decode_more decode_richer load Arm64.RicherRuns.load_bytes
locate_env s a b c = rw (a, b, c)
    (refl, refl, refl, refl, refl, refl, refl, refl, omega, refl, refl, refl, refl, (omega, omega))

pub enter_runtime : (s : Machine) →
    load 4 s.registers.pc s.bytes ≡ 0x{start[17]:08X} →
    load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x{start[18]:08X} →
    load 4 (wrap (s.registers.pc + 8)) s.bytes ≡ 0x{start[19]:08X} →
    triple s (load 4 s.registers.pc s.bytes) (load 4 (wrap (s.registers.pc + 4)) s.bytes)
      (load 4 (wrap (s.registers.pc + 8)) s.bytes) none
      (λ v. (reg v.registers 4 ≡ wrap s.registers.sp)
        × (reg v.registers 28 ≡ wrap (s.registers.pc + 12))
        × (v.registers.pc ≡ wrap (s.registers.pc + 924)))
unfolding decode decode_more decode_richer
enter_runtime s a b c = rw (a, b, c)
    (refl, refl, refl, refl, refl, refl, refl, refl, omega, refl, refl, refl, refl, (omega, omega, omega))

abbrev jumps : Machine → ℕ → ℕ → Type 0
jumps s w offset =
  elim (decode w) [
    none ↦ (some s ≡ none)
    | some i ↦ (is_predictable i ≡ true)
        × (access_of i s.registers ≡ none)
        × (execute i s ≡ record s {{ registers = with_pc (wrap (s.registers.pc + offset)) s.registers }})
  ]

pub hosted : (s : Machine) → load 4 s.registers.pc s.bytes ≡ 0xB50000BB →
    eqb (reg s.registers 27) 0 ≡ false → jumps s (load 4 s.registers.pc s.bytes) 20
unfolding decode decode_more decode_richer
hosted s fetch live = rw fetch (refl, refl, rw live refl)

pub direct : (s : Machine) → load 4 s.registers.pc s.bytes ≡ 0xB50000BB →
    reg s.registers 27 ≡ 0 → jumps s (load 4 s.registers.pc s.bytes) 4
unfolding decode decode_more decode_richer
direct s fetch empty = rw fetch (refl, refl, rw empty refl)

abbrev scan : Machine → ℕ → ℕ → Type 0
scan s a b =
  let p = reg s.registers 16 in
  let word = wrap (load 8 p s.bytes) in
  elim (decode a) [
    none ↦ (some s ≡ none)
    | some i ↦
      let t = execute i s in
      (is_predictable i ≡ true)
      × (access_of i s.registers ≡ some (reads p 8))
      × (t.registers.pc ≡ wrap (s.registers.pc + 4))
      × (t.bytes ≡ s.bytes)
      × (reg t.registers 16 ≡ wrap (p + 8))
      × (reg t.registers 27 ≡ word)
      × elim (decode b) [
          none ↦ (some s ≡ none)
          | some j ↦
            let u = execute j t in
            (is_predictable j ≡ true)
            × (access_of j t.registers ≡ none)
            × (u.bytes ≡ s.bytes)
            × (reg u.registers 16 ≡ wrap (p + 8))
            × (reg u.registers 27 ≡ word)
            × (word ≡ 0 → u.registers.pc ≡ wrap (s.registers.pc + 8))
            × (eqb word 0 ≡ false → u.registers.pc ≡ wrap s.registers.pc)
        ]
  ]

pub scan_env : (s : Machine) →
    load 4 s.registers.pc s.bytes ≡ 0x{start[3]:08X} →
    load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x{start[4]:08X} →
    scan s (load 4 s.registers.pc s.bytes) (load 4 (wrap (s.registers.pc + 4)) s.bytes)
unfolding decode decode_more decode_richer
scan_env s a b = rw (a, b)
  (refl, refl, refl, refl, omega, refl,
    (refl, refl, refl, omega, refl, λ done. rw done omega, λ again. rw again omega))

-- A finite number of non-null environment pointers followed by NULL.
pub data Env : Type 0 where
    sentinel : Env
    pointer : Env → Env

abbrev terminated : Env → ℕ → Bytes → Type 0
terminated sentinel p mem = wrap (load 8 p mem) ≡ 0
terminated (pointer rest) p mem =
    (eqb (wrap (load 8 p mem)) 0 ≡ false) × terminated rest (wrap (p + 8)) mem

abbrev aux_address : Env → ℕ → ℕ
aux_address sentinel p = wrap (p + 8)
aux_address (pointer rest) p = aux_address rest (wrap (p + 8))

abbrev traverse : Env → Option Machine → Option Machine
traverse sentinel state = advance (advance state)
traverse (pointer rest) state = traverse rest (advance (advance state))

abbrev at_aux : Machine → ℕ → Option Machine → Type 0
at_aux s p final = elim final [
    none ↦ ⊥
    | some u ↦ (u.registers.pc ≡ wrap (s.registers.pc + 8))
      × (reg u.registers 16 ≡ p)
      × (reg u.registers 27 ≡ 0)
      × (u.registers.sp ≡ s.registers.sp)
      × (u.bytes ≡ s.bytes)
]

env_frame : (s u : Machine) (p q : ℕ) (final : Option Machine) →
    u.registers.pc ≡ s.registers.pc → u.registers.sp ≡ s.registers.sp →
    u.bytes ≡ s.bytes → q ≡ p → at_aux u q final → at_aux s p final
env_frame s u p q none pc sp mem eq h = absurd h
env_frame s u p q (some v) pc sp mem eq h =
    (rw (h.0, pc) refl, rw (h.1, eq) refl, h.2, rw (h.3, sp) refl, rw (h.4, mem) refl)

pub traverse_env : (xs : Env) (s : Machine) →
    wrap s.registers.pc ≡ s.registers.pc →
    load 4 s.registers.pc s.bytes ≡ 0x{start[3]:08X} →
    load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x{start[4]:08X} →
    terminated xs (reg s.registers 16) s.bytes →
    at_aux s (aux_address xs (reg s.registers 16)) (traverse xs (some s))
unfolding decode decode_more decode_richer
traverse_env sentinel s pc a b h =
    rw (a, b) (rw h omega, omega, h, refl, refl)
traverse_env (pointer xs) s pc a b h =
    let next = advance (advance (some s)) in
    let u : Machine = elim next [ none ↦ s | some t ↦ t ] in
    let live : next ≡ some u = rw (a, b) refl in
    let loop : u.registers.pc ≡ s.registers.pc = rw (a, b, h.0) (omega pc) in
    let addr : reg u.registers 16 ≡ wrap (reg s.registers 16 + 8) = rw (a, b) omega in
    let mem : u.bytes ≡ s.bytes = rw (a, b) refl in
    let stack : u.registers.sp ≡ s.registers.sp = rw (a, b) refl in
    let ih = traverse_env xs u (rw loop pc) (rw (loop, mem) a) (rw (loop, mem) b)
        (rw (addr, mem) h.1) in
    rw (live) (env_frame s u (aux_address xs (wrap (reg s.registers 16 + 8))) (aux_address xs (reg u.registers 16)) (traverse xs (some u)) loop stack mem (rw addr refl) ih)


-- Start at the actual process entry, without resetting PC or memory.
abbrev initial_env : Machine → ℕ
initial_env s =
    let p = wrap (wrap s.registers.sp + 0) in
    wrap (p + 8 * load 8 p s.bytes + 16)

pub startup_env : (xs : Env) (s : Machine) →
    load 4 s.registers.pc s.bytes ≡ 0x{start[0]:08X} →
    load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x{start[1]:08X} →
    load 4 (wrap (wrap (s.registers.pc + 4) + 4)) s.bytes ≡ 0x{start[2]:08X} →
    load 4 (wrap (s.registers.pc + 12)) s.bytes ≡ 0x{start[3]:08X} →
    load 4 (wrap (wrap (s.registers.pc + 12) + 4)) s.bytes ≡ 0x{start[4]:08X} →
    terminated xs (initial_env s) s.bytes →
    let next = advance (advance (advance (some s))) in
    let u : Machine = elim next [ none ↦ s | some t ↦ t ] in
    (next ≡ some u) × (u.registers.pc ≡ wrap (s.registers.pc + 12))
    × (u.registers.sp ≡ s.registers.sp) × (u.bytes ≡ s.bytes)
    × at_aux u (aux_address xs (initial_env s)) (traverse xs next)
unfolding decode decode_more decode_richer load Arm64.RicherRuns.load_bytes
startup_env xs s a b c d e term =
    let next = advance (advance (advance (some s))) in
    let u : Machine = elim next [ none ↦ s | some t ↦ t ] in
    let live : next ≡ some u = rw (a, b, c) refl in
    let pc : u.registers.pc ≡ wrap (s.registers.pc + 12) = rw (a, b, c) omega in
    let mem : u.bytes ≡ s.bytes = rw (a, b, c) refl in
    let addr : reg u.registers 16 ≡ initial_env s = rw (a, b, c) omega in
    let done = traverse_env xs u (rw pc omega) (rw (pc, mem) d) (rw (pc, mem) e)
        (rw (addr, mem) term) in
    (live, pc, rw (a, b, c) refl, mem,
        rw live (env_frame u u (aux_address xs (initial_env s)) (aux_address xs (reg u.registers 16))
            (traverse xs (some u)) refl refl refl (rw addr refl) done))

-- Search for AT_PAGESZ before AT_NULL, consuming real pairs in memory.
pub data Search : Type 0 where
    page_entry : Search
    skip : Search → Search

abbrev has_page : Search → ℕ → Bytes → ℕ → Type 0
has_page page_entry p mem size =
    (wrap (load 8 p mem) ≡ 6)
    × (wrap (load 8 (wrap (p + 8)) mem) ≡ size)
has_page (skip rest) p mem size =
    (eqb (wrap (load 8 p mem)) 0 ≡ false)
    × (eqb (wrap (load 8 p mem)) 6 ≡ false)
    × has_page rest (wrap (p + 16)) mem size

abbrev pair_step : Option Machine → Option Machine
pair_step state = advance (advance (advance (advance state)))

abbrev search_page : Search → Option Machine → Option Machine
search_page page_entry state = pair_step state
search_page (skip rest) state = search_page rest (pair_step state)

abbrev found_page : Machine → ℕ → Option Machine → Type 0
found_page s size state = elim state [
    none ↦ ⊥
    | some u ↦ (u.registers.pc ≡ wrap (s.registers.pc + 16))
      × (reg u.registers 1 ≡ size)
      × (reg u.registers 27 ≡ reg s.registers 27)
      × (u.registers.sp ≡ s.registers.sp)
      × (u.bytes ≡ s.bytes)
]

page_frame : (s u : Machine) (size : ℕ) (final : Option Machine) →
    u.registers.pc ≡ s.registers.pc → u.registers.sp ≡ s.registers.sp →
    u.bytes ≡ s.bytes → reg u.registers 27 ≡ reg s.registers 27 →
    found_page u size final → found_page s size final
page_frame s u size none pc sp mem host h = absurd h
page_frame s u size (some v) pc sp mem host h =
    (rw (h.0, pc) refl, h.1, rw (h.2, host) refl, rw (h.3, sp) refl, rw (h.4, mem) refl)

pub find_page : (xs : Search) (s : Machine) (size : ℕ) →
    wrap s.registers.pc ≡ s.registers.pc →
    load 4 s.registers.pc s.bytes ≡ 0x{start[5]:08X} →
    load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x{start[6]:08X} →
    load 4 (wrap (wrap (s.registers.pc + 4) + 4)) s.bytes ≡ 0x{start[7]:08X} →
    load 4 (wrap (wrap (wrap (s.registers.pc + 4) + 4) + 4)) s.bytes ≡ 0x{start[8]:08X} →
    has_page xs (reg s.registers 16) s.bytes size →
    found_page s size (search_page xs (some s))
unfolding decode decode_more decode_richer
find_page page_entry s size pc a b c d h =
    rw (a, b, h.0, c, d) (grind_qf only (h.0), h.1, refl, refl, refl)
find_page (skip xs) s size pc a b c d h =
    let next = pair_step (some s) in
    let u : Machine = elim next [ none ↦ s | some t ↦ t ] in
    let key = wrap (load 8 (reg s.registers 16) s.bytes) in
    let nz : eqb (wrap (wrap key + (2 ^ 64 - 1 - 6) + 1)) 0 ≡ false =
        grind_qf only (h.1) in
    let live : next ≡ some u = rw (a, b, h.0, c, d) refl in
    let loop : u.registers.pc ≡ s.registers.pc = rw (a, b, h.0, c, d, nz) (omega pc) in
    let addr : reg u.registers 16 ≡ wrap (reg s.registers 16 + 16) = rw (a, b, h.0, c, d) omega in
    let mem : u.bytes ≡ s.bytes = rw (a, b, h.0, c, d) refl in
    let stack : u.registers.sp ≡ s.registers.sp = rw (a, b, h.0, c, d) refl in
    let host : reg u.registers 27 ≡ reg s.registers 27 = rw (a, b, h.0, c, d) refl in
    let ih = find_page xs u size (rw loop pc) (rw (loop, mem) a) (rw (loop, mem) b)
        (rw (loop, mem) c) (rw (loop, mem) d) (rw (addr, mem) h.2) in
    rw live (page_frame s u size (search_page xs (some u)) loop stack mem host ih)

abbrev refuse : Machine → ℕ → ℕ → ℕ → Type 0
refuse s status a b =
  elim (decode a) [
    none ↦ (some s ≡ none)
    | some i ↦
      let t = execute i s in
      (is_predictable i ≡ true) × (access_of i s.registers ≡ none)
      × (t.registers.pc ≡ wrap (s.registers.pc + 4)) × (t.bytes ≡ s.bytes)
      × elim (decode b) [
          none ↦ (some t ≡ none)
          | some j ↦
            let u = execute j t in
            (is_predictable j ≡ true) × (access_of j t.registers ≡ none)
            × (u.registers.pc ≡ wrap (s.registers.pc + 8))
            × (u.bytes ≡ s.bytes)
            × (reg u.registers 0 ≡ status) × (reg u.registers 8 ≡ 94)
            × (load 4 u.registers.pc u.bytes ≡ 0xD4000001)
            × (load 4 (wrap (u.registers.pc + 4)) u.bytes ≡ 0xD4200000)
        ]
  ]

pub exit_request : (s : Machine) →
    load 4 s.registers.pc s.bytes ≡ 0xD2800FA0 →
    load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0xD2800BC8 →
    load 4 (wrap (wrap (s.registers.pc + 4) + 4)) s.bytes ≡ 0xD4000001 →
    load 4 (wrap (wrap (wrap (s.registers.pc + 4) + 4) + 4)) s.bytes ≡ 0xD4200000 →
    refuse s 125 (load 4 s.registers.pc s.bytes) (load 4 (wrap (s.registers.pc + 4)) s.bytes)
unfolding decode decode_more decode_richer
exit_request s a b c d = rw (a, b) (refl, refl, refl, refl,
   (refl, refl, omega, refl, refl, refl, c, d))

pub unsupported_page : (s : Machine) →
    load 4 s.registers.pc s.bytes ≡ 0x{start[13]:08X} →
    load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x{start[14]:08X} →
    load 4 (wrap (wrap (s.registers.pc + 4) + 4)) s.bytes ≡ 0x{start[15]:08X} →
    load 4 (wrap (wrap (wrap (s.registers.pc + 4) + 4) + 4)) s.bytes ≡ 0x{start[16]:08X} →
    refuse s 126 (load 4 s.registers.pc s.bytes) (load 4 (wrap (s.registers.pc + 4)) s.bytes)
unfolding decode decode_more decode_richer
unsupported_page s a b c d = rw (a, b) (refl, refl, refl, refl,
   (refl, refl, omega, refl, refl, refl, c, d))

-- A route ends at the branch, never directly at the table load.
-- Each continuation starts in the complete post-state of that branch.
abbrev gated : Machine → ℕ → ℕ → ℕ → Type 0
gated s index first second =
  let t = record s {{ registers = with_pc (wrap (s.registers.pc + 20)) s.registers }} in
  let u = record s {{ registers = with_pc (wrap (s.registers.pc + 4)) s.registers }} in
  load 4 s.registers.pc s.bytes ≡ 0xB50000BB →
    (eqb (reg s.registers 27) 0 ≡ false →
        jumps s (load 4 s.registers.pc s.bytes) 20
        × (load 4 t.registers.pc t.bytes ≡ first →
           load 4 (wrap (t.registers.pc + 4)) t.bytes ≡ second → dispatch t index))
    × (reg s.registers 27 ≡ 0 →
        jumps s (load 4 s.registers.pc s.bytes) 4
        × (load 4 u.registers.pc u.bytes ≡ 0xD2800FA0 →
           load 4 (wrap (u.registers.pc + 4)) u.bytes ≡ 0xD2800BC8 →
           load 4 (wrap (wrap (u.registers.pc + 4) + 4)) u.bytes ≡ 0xD4000001 →
           load 4 (wrap (wrap (wrap (u.registers.pc + 4) + 4) + 4)) u.bytes ≡ 0xD4200000 →
           refuse u 125 (load 4 u.registers.pc u.bytes) (load 4 (wrap (u.registers.pc + 4)) u.bytes)))

pub guarded : (s : Machine) (index first second : ℕ) →
    ((t : Machine) → load 4 t.registers.pc t.bytes ≡ first →
        load 4 (wrap (t.registers.pc + 4)) t.bytes ≡ second → dispatch t index) →
    gated s index first second
guarded s index first second transfer_ok fetch =
    (λ live. (hosted s fetch live, transfer_ok _), λ empty. (direct s fetch empty, exit_request _))
""" + pages(start)


GATE = gate(START)
BASE_COUNT = 4
GUARDED_COUNT = 39
LINKED_COUNT = 130


def adapter(name):
    path = name.removeprefix(b"rattle_shim_").rsplit(b"_", 1)[0]
    return re.sub(rb"_([0-9a-f]{2})", lambda m: bytes([int(m[1], 16)]), path) + b"::adapter"


def sites(elf, symbols):
    names = {adapter(name): name for name in symbols}
    if len(names) != len(symbols):
        raise ValueError("duplicate adapter name")
    entries = LEAVES["symbols"](elf, names, max_bytes=4096)
    result = {}
    for name, (pc, code) in entries.items():
        calls = [i for i, word in enumerate(code) if word == 0xD63F0200]
        if len(calls) != 1 or calls[0] < 2:
            raise ValueError(f"expected one BLR X16 in {name!r}")
        start = calls[0] - 2
        result[names[name]] = (pc + 4 * start, code[start:start+3])
    return result


def generate(elf, table):
    wanted, symbols = imports(elf, table)
    calls = sites(elf, symbols)
    guarded = any(len(code) != 2 for _, code in symbols.values())
    if guarded:
        check_entry(elf)
        if any(code[:-2] != GUARD for _, code in symbols.values()):
            raise ValueError("invalid guard on AnTT table transfer")
    header = HEADER + (GATE if guarded else "")
    extra = GUARDED_COUNT if guarded else BASE_COUNT
    if guarded:
        entry, = struct.unpack_from("<Q", elf, 24)
        text, length, _ = layout(elf)
        if entry + 4 * len(START) > text + length or entry + 3544 + 4 > text + length:
            raise ValueError("startup or runtime destination outside executable segment")
        header += linked_startup(entry, START, elf[entry:entry + ENTRY_BYTES],
                                 elf[entry+992:entry+992 + RUNTIME_BYTES], startup_objects(elf))
        extra += LINKED_COUNT
    proof = header + f"\n-- Compiler SHA256 {sha256(elf).hexdigest()}\n"
    for name, (pc, code) in symbols.items():
        index = wanted[name]
        site, trio = calls[name]
        slot = pc + 4 * (len(code) - 2)
        code = code[-2:]
        continuation = "gated" if guarded else "legacy"
        handoff = (f"guarded _ {index} 0x{code[0]:08X} 0x{code[1]:08X} placed_{index}"
                   if guarded else f"placed_{index} _")
        proof += f"""
-- {name.decode()}
pub placed_{index} : (s : Machine) →
  load 4 s.registers.pc s.bytes ≡ 0x{code[0]:08X} →
  load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x{code[1]:08X} → dispatch s {index}
unfolding decode decode_more decode_richer load Arm64.RicherRuns.load_bytes
placed_{index} s first second = rw (first, second) (refl, refl, refl, refl, (refl, refl, refl))

pub slot_{index} : (s : Machine) → dispatch (entry s 0x{slot:X} [ 0x{code[0]:08X}, 0x{code[1]:08X} ]) {index}
unfolding extent load
slot_{index} s = placed_{index} (entry s 0x{slot:X} [ 0x{code[0]:08X}, 0x{code[1]:08X} ]) refl refl

pub route_{index} : (s : Machine) (page : ℕ) →
    s.registers.pc ≡ page * 4096 + 0x{site:X} →
    load 4 s.registers.pc s.bytes ≡ 0x{trio[0]:08X} →
    load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x{trio[1]:08X} →
    load 4 (wrap (s.registers.pc + 8)) s.bytes ≡ 0x{trio[2]:08X} →
    route {continuation} s (load 4 s.registers.pc s.bytes) (load 4 (wrap (s.registers.pc + 4)) s.bytes)
      (load 4 (wrap (s.registers.pc + 8)) s.bytes) (page * 4096 + 0x{pc:X})
      {index} 0x{code[0]:08X} 0x{code[1]:08X}
unfolding decode decode_more decode_richer
route_{index} s page here a b c = rw (a, b, c)
    (refl, refl, refl, refl, refl, refl, refl, refl, omega, refl, omega, omega, refl, refl, {handoff})
"""
    return proof, 3 * len(symbols) + extra


def controls(checker, elf, table):
    first = table.splitlines()[0]
    pc, code = LEAVES["symbols"](elf, {first: None})[first]
    guarded = len(code) == 7
    if guarded:
        # Each guard is checked against the same universal branch and exit lemmas.
        entry, = struct.unpack_from("<Q", elf, 24)
        for i in range(len(START)):
            changed = bytearray(elf[:entry + 4 * len(START)])
            changed[entry + 4 * i] ^= 1
            try:
                check_entry(changed)
            except ValueError as error:
                if "startup" not in str(error):
                    raise
            else:
                raise ValueError(f"accepted changed startup word {i}")
        # Feed a plausible ADR to AnTT directly. It still reaches the
        # syscall veneer, but clobbers the reserved host register X27.
        words = list(START)
        words[18] = 0x1000005B
        LEAVES["expect_rejection"](checker, HEADER + gate(words), GUARDED_COUNT, "enter_runtime")
        # Leave the machine code intact and claim that the sentinel
        # itself is the first auxiliary-vector word.
        wrong = GATE.replace("aux_address sentinel p = wrap (p + 8)",
                             "aux_address sentinel p = wrap p")
        LEAVES["expect_rejection"](checker, HEADER + wrong, GUARDED_COUNT, "traverse_env")
        print("rejected an auxiliary pointer at the environment sentinel", flush=True)
        raw = elf[entry:entry + ENTRY_BYTES]
        runtime = elf[entry+992:entry+992 + RUNTIME_BYTES]
        objects = startup_objects(elf)
        linked = linked_startup(entry, START, raw, runtime, objects)
        # Keep the decoded word specification unchanged. Mutate only the
        # last byte of the installed runtime branch.
        bad = linked_startup(entry, START, raw[:79] + bytes([raw[79] ^ 1]) + raw[80:], runtime, objects)
        LEAVES["expect_rejection"](checker, HEADER + GATE + bad, GUARDED_COUNT + LINKED_COUNT, "image_4096")
        print("rejected changed runtime branch byte in the loaded image", flush=True)
        # Change only the destination of LDUR X2,[X7] to X0 in the ELF overlay.
        altered = bytearray(runtime)
        altered[16] ^= 2
        bad = linked_startup(entry, START, raw, altered, objects)
        LEAVES["expect_rejection"](checker, HEADER + GATE + bad, GUARDED_COUNT + LINKED_COUNT, "argv_4096")
        print("rejected changed argv load destination in the runtime image", flush=True)
        # CSEL HI -> LS in the actual bytes, leaving the expected words intact.
        altered = bytearray(runtime)
        altered[4 * (len(ARGV) + 8) + 1] ^= 0x10
        bad = linked_startup(entry, START, raw, altered, objects)
        LEAVES["expect_rejection"](checker, HEADER + GATE + bad, GUARDED_COUNT + LINKED_COUNT, "scan_4096")
        print("rejected reversed pointer selection in the runtime image", flush=True)
        # Change only the installed LDURB base, leaving the expected
        # instruction, pointer scan and argument bytes untouched.
        altered = bytearray(runtime)
        altered[1088 - 992] ^= 0x20
        bad = linked_startup(entry, START, raw, altered, objects)
        LEAVES["expect_rejection"](checker, HEADER + GATE + bad, GUARDED_COUNT + LINKED_COUNT, "string_4096")
        print("rejected LDURB from X7 instead of X6 in the runtime image", flush=True)
        wrong = linked.replace("wrap (p + 1))\n    × (reg v.registers 7",
                               "wrap (p + 2))\n    × (reg v.registers 7", 1)
        LEAVES["expect_rejection"](checker, HEADER + GATE + wrong, GUARDED_COUNT + LINKED_COUNT, "string_round")
        print("rejected two-byte stride in the argument string specification", flush=True)
        altered = bytearray(runtime)
        altered[1148 - 992] ^= 1
        bad = linked_startup(entry, START, raw, altered, objects)
        LEAVES["expect_rejection"](checker, HEADER + GATE + bad, GUARDED_COUNT + LINKED_COUNT, "environment_4096")
        print("rejected changed environment destination X11 instead of X10", flush=True)
        # Change only the second pointer loop. The matching argv code
        # at +1016 must not supply the fetch proof for this branch.
        altered = bytearray(runtime)
        altered[1204 - 992] ^= 1
        bad = linked_startup(entry, START, raw, altered, objects)
        LEAVES["expect_rejection"](checker, HEADER + GATE + bad, GUARDED_COUNT + LINKED_COUNT, "auxiliary_4096")
        print("rejected changed environment back edge with argv loop intact", flush=True)
        wrong = linked.replace("highest xs env begin mem", "highest xs env 0 mem", 1)
        LEAVES["expect_rejection"](checker, HEADER + GATE + wrong, GUARDED_COUNT + LINKED_COUNT, "scan_envp")
        print("rejected discarding the maximum argument pointer before the environment scan", flush=True)
        # The two byte scans use identical loop bodies, separated by
        # a move saving the second string's start in X8.
        for offset in (1224, 1284):
            altered = bytearray(runtime)
            altered[offset - 992] ^= 0x20
            bad = linked_startup(entry, START, raw, altered, objects)
            LEAVES["expect_rejection"](checker, HEADER + GATE + bad, GUARDED_COUNT + LINKED_COUNT, "tail_4096")
            print(f"rejected changed byte load at entry + {offset}", flush=True)
        object_controls(elf, objects)
        bounds_controls(checker, entry, raw, runtime, objects)
        # Displacement, indirect call, translated syscall number and SVC.
        for offset, mask in ((1440, 8), (1448, 0x20), (652, 0x20), (852, 0x20)):
            sysinfo_control(checker, entry, raw, runtime, objects, offset, mask)
        reply_controls(checker, entry, raw, runtime, objects)
        limit_controls(checker, entry, raw, runtime, objects)
        guard_controls(checker, entry, raw, runtime, objects)
        retry_bound_controls(checker, entry)
        # Independently require the instruction semantics to refute a minimum.
        wrong = linked.replace("cond (ltb best value) value best", "cond (ltb value best) value best")
        LEAVES["expect_rejection"](checker, HEADER + GATE + wrong, GUARDED_COUNT + LINKED_COUNT, "argv_round")
        print("rejected minimum in place of the largest argument pointer", flush=True)
        before, sep, after = linked.partition("pub boot_16384 :")
        if not sep:
            raise ValueError("missing startup theorem")
        wrong = before + sep + after.replace(f"u.registers.pc ≡ {entry+992}",
                                             f"u.registers.pc ≡ {entry+996}", 1)
        LEAVES["expect_rejection"](checker, HEADER + GATE + wrong, GUARDED_COUNT + LINKED_COUNT, "boot_16384")
        print("rejected wrong runtime destination for 16 KiB pages", flush=True)
        before, sep, after = linked.partition("pub boot_unsupported :")
        if not sep:
            raise ValueError("missing unsupported-page theorem")
        wrong = before + sep + after.replace("reg u.registers 0 ≡ 126", "reg u.registers 0 ≡ 125", 1)
        LEAVES["expect_rejection"](checker, HEADER + GATE + wrong, GUARDED_COUNT + LINKED_COUNT, "boot_unsupported")
        print("rejected wrong unsupported-page exit status", flush=True)
        # A zero pointer in the value field is not an AT_NULL tag.
        wrong = linked.replace("no_page page_entry p mem = wrap (load 8 p mem)",
                               "no_page page_entry p mem = wrap (load 8 (wrap (p + 8)) mem)")
        LEAVES["expect_rejection"](checker, HEADER + GATE + wrong, GUARDED_COUNT + LINKED_COUNT, "scan_missing")
        print("rejected testing the auxiliary value instead of its tag", flush=True)
        for i in range(len(GUARD)):
            changed = bytearray(elf)
            changed[pc + 4 * i] ^= 1
            try:
                generate(bytes(changed), table)
            except ValueError as error:
                if "invalid guard" not in str(error):
                    raise
            else:
                raise ValueError("accepted a changed guard")
        pc += 20
        print("altered startup, clobbered host register and changed guard rejected", flush=True)
    site, _ = sites(elf, [first])[first]
    offset, = struct.unpack_from("<I", elf, site + 4)
    for location, word, error_name in ((pc, 0xF9400770, "placed_0"),
                                       (pc + 4, 0xD61F0220, "placed_0"),
                                       (site + 4, offset ^ 0x400, "route_0")):
        changed = bytearray(elf)
        struct.pack_into("<I", changed, location, word)
        proof, _ = generate(bytes(changed), table)
        # Only rerun the affected adapter and stub for each negative case.
        case = proof.split("-- " + first.decode() + "\n", 1)[1].split("-- rattle_shim_", 1)[0]
        LEAVES["expect_rejection"](checker, HEADER + (GATE if guarded else "") + case,
                                   3 + (GUARDED_COUNT if guarded else BASE_COUNT), error_name)
    names = table.splitlines(keepends=True)
    names[0], names[1] = names[1], names[0]
    swapped = b"".join(names)
    try:
        generate(elf[:-len(table)] + swapped, swapped)
    except ValueError as error:
        if "wrong shim table" not in str(error):
            raise
    else:
        raise ValueError("accepted reordered shim list and trailer")
    print("wrong slot, wrong branch register, bad relocation and reordered ABI rejected", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--checker", type=Path, default=HERE.parents[1] / "antt-linux")
    parser.add_argument("--test", action="store_true", help="also run negative controls")
    args = parser.parse_args()
    elf = (args.kit / "rattle-compiler.elf").read_bytes()
    table = (args.kit / "shims.txt").read_bytes()
    proof, count = generate(elf, table)
    # Full startup and all adapters share a single no-cache run.
    LEAVES["check_module"](args.checker.resolve(), proof, count, timeout=600)
    print(f"checked {proof.count('pub placed_')} compiler shims, image SHA256 {sha256(elf).hexdigest()}", flush=True)
    if args.test:
        controls(args.checker.resolve(), elf, table)
