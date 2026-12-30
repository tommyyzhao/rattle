#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prove the compiler's linked ARM64 transfers into the AnTT table."""
import argparse
import re
from hashlib import sha256
from pathlib import Path
from verified import HERE, LEAVES
from standalone import GUARD, START, check_entry, imports

HEADER = """-- SPDX-License-Identifier: Apache-2.0
from Arm64.Decode use decode, decode_more
from Arm64.Execute use Access, Machine, access_of, execute, is_predictable, load, reads, wrap
from Arm64.State use reg, with_pc, with_reg
from Arm64.Richer use decode_richer
from IntegerFlags.Translation use entry
from IntegerFlags.Linked use extent
from Prim.Native.Nat use ℕ, ◌+◌, ◌*◌, ◌^◌, ◌-◌
from native.Bool use eqb
from std.Bool use true, false
from std.List use [], ◌∷◌
from std.Option use Option, none, some
from std.Path use refl, ◌≡◌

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
GUARDED_COUNT = 23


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
    import struct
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
        try:
            LEAVES["check_module"](checker, HEADER + gate(words), GUARDED_COUNT)
        except ValueError as error:
            if "in `enter_runtime`" not in str(error):
                raise
        else:
            raise ValueError("accepted ADR to the wrong register")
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
        try:
            LEAVES["check_module"](checker, HEADER + (GATE if guarded else "") + case,
                                   3 + (GUARDED_COUNT if guarded else BASE_COUNT))
        except ValueError as error:
            if f"in `{error_name}`" not in str(error):
                raise
        else:
            raise ValueError("accepted an altered table transfer")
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
    LEAVES["check_module"](args.checker.resolve(), proof, count)
    print(f"checked {proof.count('pub placed_')} compiler shims, image SHA256 {sha256(elf).hexdigest()}", flush=True)
    if args.test:
        controls(args.checker.resolve(), elf, table)
