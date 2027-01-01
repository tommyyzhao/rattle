# SPDX-License-Identifier: Apache-2.0
"""Build and prove a one-read, one-write executable for a linked u64 leaf."""
import struct

IMPORTS = """from Arm64.Execute use stored
from IntegerFlags.Process use buffer
from IntegerFlags.Write use emit, output, written
from std.Path use ap
"""

# MOVZ X1, #0x41, LSL #16, STUR X0,[X1], then write(1, X1, 8).
WRITE = (0xD2A00821, 0xF8000020, 0xD2800020, 0xD2800102, 0xD2800808, 0xD4000001)
# SUB X0,X0,#8, CBNZ X0,+12, exit(0) or exit(126).
DONE = (0xD1002000, 0xB5000060, 0xD2800BA8, 0xD4000001,
        0xD2800FC0, 0xD2800BA8, 0xD4000001)


def words(sequence):
    return ", ".join(f"0x{w:08X}" for w in sequence)


CALL_IMPORTS = """from Arm64.State use reg
"""


def invoke(leaf, start):
    # The two inputs have already been loaded. Reuse their first buffer
    # slot as the virtual return stack. Skip BRK on the way to write.
    resume = start + 4 * (4 + len(leaf) + 1)
    if resume >> 16 != 0x40:
        raise ValueError("unexpected continuation address")
    # MOVZ X4,#0x41,LSL#16; MOVZ/MOVK X30; STUR X30,[X4].
    return (0xD2A00824, 0xD280001E | ((resume & 65535) << 5),
            0xF2A0081E, 0xF800009E, *leaf, 0xD4200000)


def execution(elf, header, entry, expr, call_leaf, initial="s"):
    """All PCs and instructions in the proof come from the emitted file."""
    raw = words(w for w, in struct.iter_unpack("<I", elf))
    code = [w for w, in struct.iter_unpack("<I", elf[header:])]
    if [i for i, word in enumerate(code) if word == 0xD4000001] != [
            4, len(code)-11, len(code)-7, len(code)-4, len(code)-1]:
        raise ValueError("expected read, write, and three exits")
    before = words(code[:4])
    after = words(code[5:-11])
    frame = ""
    if call_leaf:
        # The actual return skips one trap word. Keep that word in the
        # ELF equality, and require the trace to fetch at the real PC.
        write = len(code) - len(WRITE) - len(DONE) - 3
        after = words(code[5:write - 1] + code[write:-11])
        frame = f"\n  let frame = record response {{ bytes = stored 8 buffer 0x{entry+4*write:X} response.bytes }} in"
    intro = f"""let file : List ℕ = [ {raw} ] in
  let m = entry {initial} 0x400000 file in
  let call = trace [ {before} ] (at_pc m 0x{entry:X}) in
  let t = pending m call in
  let response = received t payload in{frame}
  let a = input payload 0 in
  let b = input payload 8 in
  let result = value a b {expr} in
  let out = emit [ {after} ] (returned t payload 16) in
  let u = pending response out in"""
    return code, intro, entry + (len(code) - 11) * 4


def proof(label, elf, expr, contract, header, entry, call_leaf=False, unique=False, source=None):
    code, intro, pc = execution(elf, header, entry, expr, call_leaf)
    expected = "frame" if call_leaf else "response"
    memory = expected + ".bytes"
    extra = evidence = ""
    if call_leaf:
        extra = "\n  × (reg u.registers 4 ≡ buffer + 8)"
        evidence = "\n   refl,"
    failed_read = words(code[5:7] + code[-3:-1])
    success = words(code[-10:-7])
    failed_write = words(code[-10:-8] + code[-6:-4])
    predicate, reason = contract
    bit_facts = ""
    if expr in ("and_ab", "or_ab", "xor_ab"):
        op = "bit_" + expr[:-3]
        bit_facts = f", {op}_comm a b, {op}-mod-two-pow 64 a b"
    agreement = ""
    if unique:
        # Every possible source result satisfying the very same clauses
        # must equal the value passed to the verified write.
        other = predicate.replace("result", "candidate")
        facts = "spec.0, spec.1" if " × " in other else "spec"
        agreement = f"\n  × ((candidate : ℕ) → ({other}) → candidate ≡ result)"
        reason += f",\n   λ candidate spec. grind_qf only ({facts})"
    binding = witness = unfold = ""
    if source is not None:
        if not unique:
            raise ValueError("source binding requires contract uniqueness")
        raw_source, claim, form = source
        # The same expression determines both the spelling and the value
        # in the write. Bind the predicate for *all* candidate results.
        binding = f"""  ({form} [ {words(label.encode())} ] {claim} {expr} ≡ [ {words(raw_source)} ])
  × ((candidate : ℕ) → holds {claim} a b candidate ≡ ({other}))
  × """
        witness = "refl, (λ candidate. refl), "
        unfold = " decimal spelling"
    return f"""
pub stdout_{label} : (s : Machine) (payload : Bytes) →
  {intro}
{binding}  (file ≡ executable [ {words(code)} ])
  × (request m call)
  × (output {expected} out 0x{pc:X} result){extra}
  × (exits u (trace [ {success} ] (written u 8)) 0)
  × ((n : ℕ) → eqb (wrap n) 8 ≡ false →
       exits u (trace [ {failed_write} ] (written u n)) 126)
  × ((n : ℕ) → eqb (wrap n) 16 ≡ false →
       exits response (trace [ {failed_read} ] (returned t payload n)) 125)
  × ({predicate}){agreement}
unfolding load stored extent value trace emit decode decode_more decode_richer{unfold}
stdout_{label} s payload =
  {intro}
  ({witness}refl,
   (refl, refl, refl, refl, refl, refl),
   (refl, refl, refl, refl, refl,
    ap (λ r. stored 8 buffer r {memory})
      (grind_qf only (zero-bit_or a, zero-bit_or b, zero-bit_or result{bit_facts})), refl),{evidence}
   (refl, refl, refl, refl),
   λ n bad.
     let nz : eqb (wrap (wrap (wrap n + (2 ^ 64 - 1 - 8) + 1))) 0 ≡ false = grind_qf only (bad) in
     rw nz (refl, refl, refl, refl),
   λ n bad.
     let nz : eqb (wrap (wrap (wrap n + (2 ^ 64 - 1 - 16) + 1))) 0 ≡ false = grind_qf only (bad) in
     rw nz (refl, refl, refl, refl),
   {reason})
"""


def host_frame(elf, header, intro, *, nested=False):
    """Prove the host frame at each syscall, including both failure branches."""
    code = [w for w, in struct.iter_unpack("<I", elf[header:])]
    failed_read = words(code[5:7] + code[-3:-1])
    success = words(code[-10:-7])
    failed_write = words(code[-10:-8] + code[-6:-4])
    engine = "invoke Arm64.RicherRuns.load_bytes Arm64.RicherRuns.stored" if nested else "emit"
    # A failed trace must never satisfy preservation via pending's fallback.
    return f"""
pub host_frame : (s : Machine) (payload : Bytes) →
  {intro}
  let keeps : Option Machine → Type 0 = λ state. elim state [
    none ↦ (some s ≡ none)
    | some final ↦
      (final.registers.x 27 ≡ s.registers.x 27)
      × (final.registers.x 28 ≡ s.registers.x 28)
      × (final.registers.sp ≡ s.registers.sp)
      × (final.registers.q ≡ s.registers.q)
  ] in
  (keeps call)
  × (keeps out)
  × (keeps (trace [ {success} ] (written u 8)))
  × ((n : ℕ) → eqb (wrap n) 8 ≡ false →
       keeps (trace [ {failed_write} ] (written u n)))
  × ((n : ℕ) → eqb (wrap n) 16 ≡ false →
       keeps (trace [ {failed_read} ] (returned t payload n)))
unfolding load stored extent trace {engine} decode decode_more decode_richer
host_frame s payload =
  ((refl, refl, refl, refl),
   (refl, refl, refl, refl),
   (refl, refl, refl, refl),
   λ n bad.
     let nz : eqb (wrap (wrap (wrap n + (2 ^ 64 - 1 - 8) + 1))) 0 ≡ false = grind_qf only (bad) in
     rw nz (refl, refl, refl, refl),
   λ n bad.
     let nz : eqb (wrap (wrap (wrap n + (2 ^ 64 - 1 - 16) + 1))) 0 ≡ false = grind_qf only (bad) in
     rw nz (refl, refl, refl, refl))
"""
