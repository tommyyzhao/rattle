#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prove the compiler's linked ARM64 transfers into the AnTT table."""
import argparse
import re
from hashlib import sha256
from pathlib import Path
from verified import HERE, LEAVES

HEADER = """-- SPDX-License-Identifier: Apache-2.0
from Arm64.Decode use decode, decode_more
from Arm64.Execute use Machine, access_of, execute, is_predictable, load, reads, wrap
from Arm64.State use reg, with_pc, with_reg
from Arm64.Richer use decode_richer
from IntegerFlags.Translation use entry
from IntegerFlags.Linked use extent
from Prim.Native.Nat use ℕ, ◌+◌, ◌*◌
from std.Bool use true
from std.List use [], ◌∷◌
from std.Option use none, some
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

abbrev route : Machine → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → Type 0
route s a b c dest index first second =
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
              × (load 4 v.registers.pc v.bytes ≡ first →
                 load 4 (wrap (v.registers.pc + 4)) v.bytes ≡ second → dispatch v index)
          ]
      ]
  ]
"""


# Review this digest and the reachable subset when changing the host ABI.
TABLE = "7f0d980a02969ff1641a5049d6054f76f6b868474d2a37431e46e7c37c17ce46"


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
    names = table.splitlines()
    # Pinned to build_host.shim_names() in this revision. A matching but
    # reordered installer file and compiler trailer must not redefine the ABI.
    if sha256(table).hexdigest() != TABLE or not elf.endswith(table):
        raise ValueError("wrong shim table")
    wanted = {name: i for i, name in enumerate(names)}
    symbols = LEAVES["symbols"](elf, wanted, prefix=b"rattle_shim_antt_")
    if {i for name, i in wanted.items() if name not in symbols} != {129, 130, 131, 132, 136}:
        raise ValueError("unexpected set of reachable AnTT shims")
    if len({pc for pc, _ in symbols.values()}) != len(symbols):
        raise ValueError("duplicate shim address")
    calls = sites(elf, symbols)
    proof = HEADER + f"\n-- Compiler SHA256 {sha256(elf).hexdigest()}\n"
    for name, (pc, code) in symbols.items():
        index = wanted[name]
        site, trio = calls[name]
        if len(code) != 2:
            raise ValueError("expected two instructions per table transfer")
        proof += f"""
-- {name.decode()}
pub placed_{index} : (s : Machine) →
  load 4 s.registers.pc s.bytes ≡ 0x{code[0]:08X} →
  load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x{code[1]:08X} → dispatch s {index}
unfolding decode decode_more decode_richer load Arm64.RicherRuns.load_bytes
placed_{index} s first second = rw (first, second) (refl, refl, refl, refl, (refl, refl, refl))

pub slot_{index} : (s : Machine) → dispatch (entry s 0x{pc:X} [ 0x{code[0]:08X}, 0x{code[1]:08X} ]) {index}
unfolding extent load
slot_{index} s = placed_{index} (entry s 0x{pc:X} [ 0x{code[0]:08X}, 0x{code[1]:08X} ]) refl refl

pub route_{index} : (s : Machine) (page : ℕ) →
    s.registers.pc ≡ page * 4096 + 0x{site:X} →
    load 4 s.registers.pc s.bytes ≡ 0x{trio[0]:08X} →
    load 4 (wrap (s.registers.pc + 4)) s.bytes ≡ 0x{trio[1]:08X} →
    load 4 (wrap (s.registers.pc + 8)) s.bytes ≡ 0x{trio[2]:08X} →
    route s (load 4 s.registers.pc s.bytes) (load 4 (wrap (s.registers.pc + 4)) s.bytes)
      (load 4 (wrap (s.registers.pc + 8)) s.bytes) (page * 4096 + 0x{pc:X})
      {index} 0x{code[0]:08X} 0x{code[1]:08X}
unfolding decode decode_more decode_richer
route_{index} s page here a b c = rw (a, b, c)
    (refl, refl, refl, refl, refl, refl, refl, refl, omega, refl, omega, omega, refl, refl, placed_{index} _)
"""
    return proof, 3 * len(symbols) + 3


def controls(checker, elf, table):
    import struct
    first = table.splitlines()[0]
    pc, _ = LEAVES["symbols"](elf, {first: None})[first]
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
            LEAVES["check_module"](checker, HEADER + case, 6)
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
    parser.add_argument("--test", action="store_true", help="also run four negative controls")
    args = parser.parse_args()
    elf = (args.kit / "rattle-compiler.elf").read_bytes()
    table = (args.kit / "shims.txt").read_bytes()
    proof, count = generate(elf, table)
    LEAVES["check_module"](args.checker.resolve(), proof, count)
    print(f"checked {(count-3)//3} compiler shims, image SHA256 {sha256(elf).hexdigest()}", flush=True)
    if args.test:
        controls(args.checker.resolve(), elf, table)
