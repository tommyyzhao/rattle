#!/usr/bin/env python3
"""Compares the model with this Mac's processor: compare.py ANTT [COUNT [richer]]

With `richer`, the instructions that only the optimizer's code uses.

It runs random instructions in `cpu.c`, then has AnTT check by computation that the model ends in the same
registers, flags, program counter and memory. A difference is an AnTT error that names the case."""
import os, random, subprocess, sys, tempfile
here = os.path.dirname(os.path.abspath(__file__)); antt = sys.argv[1]; count = int(sys.argv[2]) if len(sys.argv) > 2 else 600
random.seed(int(os.environ.get("SEED", "1")))
usable = [i for i in range(30) if i != 18]
edge = [0, 1, 2, 3, 63, 64, 127, 128, 255, 2**31 - 1, 2**31, 2**32 - 1, 2**32, 2**63 - 1, 2**63, 2**63 + 1, 2**64 - 1, 2**64 - 2]
value = lambda: random.choice([random.choice(edge), random.getrandbits(64), random.getrandbits(random.randrange(1, 65))])
reg = lambda: random.choice(usable + [31])
def float_bits(double):
    e, m = (11, 52) if double else (8, 23); ones = (1 << e) - 1; sign = random.getrandbits(1) << (e + m)
    kind = random.randrange(10)
    if kind == 0: return sign  # zero
    if kind == 1: return sign | ones << m  # infinity
    if kind == 2: return sign | ones << m | 1 << (m - 1) | random.getrandbits(m - 1)  # quiet
    if kind == 3: return sign | ones << m | (random.getrandbits(m - 1) or 1)  # signaling
    if kind == 4: return sign | (random.getrandbits(m) >> random.randrange(m))  # subnormal
    if kind == 5: return sign | random.choice([ones - 1, 1]) << m | random.choice([0, (1 << m) - 1, 1])
    if kind == 6: return sign | random.randrange(1, ones) << m | random.getrandbits(m)
    near = (ones >> 1) + random.randrange(-3, 70 if random.random() < .5 else 4)  # close to one, or to a whole number
    return sign | near << m | (random.getrandbits(m) >> (k := random.randrange(m)) << k)
def case():
    x = [f"{value():x}" for _ in range(30)]
    if random.random() < .2: x[random.choice(usable)] = x[random.choice(usable)]
    d, n, m, a = reg(), reg(), reg(), reg(); kind = random.choice("logic sum shift madd csel movz movk ubfm sbfm memory memory memory literal adr branch if if br cfinv adc adc ror div div msub umulh csinc extr clz rbit bfm hint q q atomic atomic atomic nonzero subi ccmp ccmp cnt addv cmeq cmeq dup umov fmov f2 f2 f2 f2 f1 f1 fma fma fma fcmp fcmp scvtf fcvtzs fcvtzs fcvt fcvt nzcv".split())
    v = [f"{value():016x}{value():016x}" for _ in range(32)]
    R = lambda top, low: top << 21 | m << 16 | low << 10 | n << 5 | d
    if kind == "logic": w = R(random.choice([0b10001010000, 0b10101010000, 0b11001010000, 0b11101010000]), 0)
    elif kind == "sum": w = R(random.choice([0b10001011000, 0b10101011000, 0b11001011000, 0b11101011000]), 0)
    elif kind == "shift": w = R(0b10011010110, random.choice([8, 9, 10]))
    elif kind == "madd": w = R(0b10011011000, a)
    elif kind == "csel": w = R(0b10011010100, random.randrange(16) << 2)
    elif kind == "movz": w = 0b110100101 << 23 | random.randrange(4) << 21 | random.getrandbits(16) << 5 | d
    elif kind == "movk": w = 0b111100101 << 23 | random.randrange(4) << 21 | random.getrandbits(16) << 5 | d
    elif kind == "ubfm": w = 0b1101001101000000 << 16 | random.randrange(64) << 10 | n << 5 | d
    elif kind == "sbfm": w = 0b1001001101000000 << 16 | random.randrange(64) << 10 | n << 5 | d
    elif kind == "memory":
        mode = random.choice([0, 0, 1, 3]); size = random.randrange(4); n = random.choice(usable); off = random.randrange(-60, 60)
        if mode and d == n: d = next(i for i in usable if i != n)
        x[n] = f"D+{random.randrange(64, 180)}"; w = size << 30 | 0b1110000 << 23 | random.randrange(2) << 22 | (off % 512) << 12 | mode << 10 | n << 5 | d
    elif kind == "literal": w = 0x98 << 24 | (random.randrange(-200, 200) % 2**19) << 5 | d
    elif kind == "adr": i = random.getrandbits(21); w = (i & 3) << 29 | 0x10 << 24 | (i >> 2) << 5 | d
    elif kind == "branch": w = 5 << 26 | (random.randrange(-200, 200) or 1) % 2**26
    elif kind == "if": w = 0x54 << 24 | ((random.randrange(-200, 200) or 1) % 2**19) << 5 | random.randrange(16)
    elif kind == "br": n = random.choice(usable); x[n] = f"C+{random.choice([i for i in range(500) if i != 256])}"; w = 0b1101011000011111000000 << 10 | n << 5
    elif kind == "adc": w = R(random.choice([0b10111010000, 0b11111010000]), 0)
    elif kind == "ror": w = R(0b10011010110, 11)
    elif kind == "div": w = R(0b10011010110, random.choice([2, 3]))
    elif kind == "msub": w = R(0b10011011000, 32 | a)
    elif kind == "umulh": w = R(0b10011011110, 31)
    elif kind == "csinc": w = R(0b10011010100, random.randrange(16) << 2 | 1)
    elif kind == "extr": w = R(0b10010011110, random.randrange(64))
    elif kind == "clz": w = 0xDAC01000 | n << 5 | d
    elif kind == "rbit": w = 0xDAC00000 | n << 5 | d
    elif kind == "bfm": w = 0b1011001101000000 << 16 | random.randrange(64) << 10 | n << 5 | d
    elif kind == "hint": w = random.choice([0xD503201F, 0xD503203F])
    elif kind == "nonzero":
        w = 0xB5 << 24 | ((random.randrange(-200, 200) or 1) % 2**19) << 5 | d
        if d < 30 and d != 18 and random.random() < .5: x[d] = "0"
    elif kind == "subi": w = 0xD1000000 | random.getrandbits(12) << 10 | (n if n < 30 else 3) << 5 | (d if d < 30 else 4)
    elif kind == "ccmp": w = 0xFA400000 | m << 16 | random.randrange(16) << 12 | n << 5 | random.randrange(16)
    elif kind in ("cnt", "addv"): w = (0x0E205800 if kind == "cnt" else 0x0E31B800) | random.randrange(32) << 5 | random.randrange(32)
    elif kind == "nzcv": w = random.choice([0xD53B4200, 0xD51B4200]) | d
    elif kind == "scvtf":
        w = random.choice([0x9E220000, 0x9E620000]) | n << 5 | random.randrange(32)
    elif kind in ("f2", "f1", "fma", "fcmp", "fcvtzs", "fcvt"):
        double = random.random() < .5; n, m, a, e = (random.randrange(32) for _ in range(4)); t = double << 22
        source = double if kind != "fcvt" else not double
        for i in (n, m, a): v[i] = f"{value():016x}" + (f"{float_bits(True):016x}" if source else f"{random.getrandbits(32):08x}{float_bits(False):08x}")
        if random.random() < .15: v[m] = v[n]
        if kind == "fma" and random.random() < .2:  # an infinity times zero, beside a NaN
            ones, size = (0x7FF << 52, 16) if double else (0xFF << 23, 8); at = random.choice([(n, m), (m, n)])
            for i, bits in ((at[0], ones), (at[1], 0), (a, ones | 1 << random.choice([22, 3]) | 4 if not double else ones | 1 << random.choice([51, 3]) | 4)):
                v[i] = v[i][:32 - size] + f"{bits:0{size}x}"
        if kind == "f2": w = random.choice([0x1E202800, 0x1E203800, 0x1E200800, 0x1E201800]) | t | m << 16 | n << 5 | e
        elif kind == "f1": w = random.choice([0x1E21C000, 0x1E244000, 0x1E24C000, 0x1E254000, 0x1E25C000]) | t | n << 5 | e
        elif kind == "fma": w = 0x1F000000 | t | m << 16 | a << 10 | n << 5 | e
        elif kind == "fcmp": w = 0x1E202000 | t | m << 16 | n << 5
        elif kind == "fcvtzs": w = 0x9E380000 | t | n << 5 | d
        else: w = (0x1E22C000 if double else 0x1E624000) | n << 5 | e
    elif kind == "atomic":
        size = random.randrange(4); n = random.choice(usable); at = random.randrange(64, 180) >> size << size; x[n] = f"D+{at}"
        if random.random() < .6 and m != n and m != 31: x[m] = f"{int.from_bytes(bytes((i * 37 + 11) % 256 for i in range(at, at + (1 << size))), 'little') | random.getrandbits(64) >> 8 * (1 << size) << 8 * (1 << size):x}"
        w = random.choice([0x38E08000, 0x38E00000, 0x08E0FC00]) | size << 30 | m << 16 | n << 5 | d
    elif kind == "q":
        n = random.choice(usable); x[n] = f"D+{random.randrange(64, 170)}"
        w = random.choice([0x3CC00000, 0x3C800000]) | (random.randrange(-60, 60) % 512) << 12 | n << 5 | random.randrange(32)
    elif kind in ("cmeq", "dup", "umov", "fmov"):
        n, m, e = (random.randrange(32) for _ in range(3))
        if kind == "cmeq" and random.random() < .7: v[m] = v[n][:16] + v[m][16:] if random.random() < .5 else v[m][:16] + v[n][16:]
        if kind == "cmeq": w = 0x6EE08C00 | m << 16 | n << 5 | e
        elif kind == "dup": w = 0x4E080400 | n << 5 | e
        elif kind == "umov": w = random.choice([0x4E083C00, 0x4E183C00]) | n << 5 | d
        else: w = random.choice([0x9E670000 | reg() << 5 | e, 0x9E660000 | n << 5 | d, 0x1E260000 | n << 5 | d])
    else: w = 0xD500401F
    return f"{w:x} {random.randrange(16):x} " + " ".join(x + v)
with tempfile.TemporaryDirectory() as t:
    subprocess.run(["clang", "-O1", "-o", f"{t}/cpu", f"{here}/cpu.c"], check=True)
    if len(sys.argv) > 3:
        import richer
        kinds = sys.argv[4:]; case = richer.cases(value, usable, float_bits, kinds)
    cases = [case() for _ in range(count)]
    out = subprocess.run([f"{t}/cpu"], input="\n".join(cases) + "\n", text=True, capture_output=True, check=True).stdout.splitlines()
    assert len(out) == count, (len(out), count)
    # The literal loads read the code around the instruction: BL to slot 516 from each slot, and the word itself.
    text = """from Arm64.Decode use decode, decode_more
from Arm64.Execute use Machine, execute, is_predictable, load, reversed, stored, zeros_above
from Arm64.Richer use decode_richer, logical_constant, repeated
from Arm64.RicherRuns use gathered, load_bytes, reversed_bits, reversed_bytes, stored as richer_stored, zeros_above as richer_zeros
from Arm64.State use Registers
from Prim.Native.Nat use ℕ, ◌%◌, ◌*◌, ◌+◌, ◌-◌, ◌/◌, ◌^◌, ◌<◌
from native.Bool use eqb, leb, ltb
from native.List use get_or
from std.Bool use Bool, cond, false, true, ◌&&◌
from std.List use List, [], map, ◌∷◌
from std.Option use Option, none, some
from std.Path use refl, ◌≡◌

code_word : (slot word : ℕ) → ℕ
code_word slot word = cond (eqb slot 256) word (0x94000000 + (516 - slot))

-- The code starts 1024 bytes before the instruction.
memory : (pc place word : ℕ) → ℕ → ℕ
memory pc place word a =
    cond (leb place a && ltb a (place + 256)) (((a - place) * 37 + 11) % 256)
      (code_word ((a - (pc - 1024)) / 4) word / 256 ^ ((a - (pc - 1024)) % 4) % 256)

numbers : ℕ → List ℕ
numbers place = map (λ i. place + i) [ """ + ", ".join(map(str, range(256))) + """ ]

start : (pc place word : ℕ) (n z c v : Bool) → (xs vs : List ℕ) → Machine
start pc place word n z c v xs vs = record {
  registers = record { x = get_or' xs; sp = 0; pc = pc; n = n; z = z; c = c; v = v; q = get_or' vs };
  bytes = memory pc place word;
}
  where
    get_or' : List ℕ → ℕ → ℕ
    get_or' list i = get_or list i 0

same : List ℕ → List ℕ → Bool
same [] [] = true
same (a ∷ more) (b ∷ others) = eqb a b && same more others
same _ _ = false

flag : Bool → ℕ
flag b = cond b 1 0

ends : (word pc place : ℕ) (n z c v : Bool) (xs vs : List ℕ) (next flags : ℕ) (after vectors bytes : List ℕ) → Bool
ends word pc place n z c v xs vs next flags after vectors bytes = elim (decode word) [
  | none ↦ false
  | some i ↦
    let last = execute i (start pc place word n z c v xs vs) in
    let r = last.registers in
    is_predictable i && eqb r.pc next && eqb (flag r.n * 8 + flag r.z * 4 + flag r.c * 2 + flag r.v) flags
    && same (map r.x [ """ + ", ".join(str(i) for i in range(30) if i != 18) + """ ]) after
    && same (map r.q [ """ + ", ".join(map(str, range(32))) + """ ]) vectors && same (map last.bytes (numbers place)) bytes
]

"""
    for k, (given, line) in enumerate(zip(cases, out)):
        f = line.split(); word, pc, data, after_pc, nzcv = (int(v, 16) for v in f[:5]); start = [int(v, 16) for v in f[5:35]]; end = [int(v, 16) for v in f[35:65]]; vs = [int(v, 16) for v in f[65:97]]; ve = [int(v, 16) for v in f[97:129]]; mem = bytes.fromhex(f[129])
        flags = int(given.split()[1], 16); b = lambda i: "true" if flags >> i & 1 else "false"
        L = lambda xs: "[ " + ", ".join(map(str, xs)) + " ]"
        text += f"case{k}_{word:08x} : ends {word} {pc} {data} {b(3)} {b(2)} {b(1)} {b(0)} {L(start)} {L(vs)} {after_pc} {nzcv} {L([v for i, v in enumerate(end) if i != 18])} {L(ve)} {L(mem)} ≡ true\nunfolding ends decode start memory numbers same flag code_word load stored decode_more zeros_above reversed decode_richer logical_constant repeated\n  reversed_bits reversed_bytes load_bytes richer_stored richer_zeros gathered\ncase{k}_{word:08x} = refl\n\n"
    os.makedirs(f"{t}/src"); open(f"{t}/src/Lib.antt", "w").write(text)
    root = os.path.realpath(f"{here}/../../../../../../antt/lib")
    open(f"{t}/antt-project.json", "w").write(f'{{"name": "Compare", "mounts": {{"std": "{root}", "native": "{root}/native", "Arm64": "{here}/..", "RattleIeee": "{here}/../../../../../logic/semantics/ieee", "RattleIntegers": "{here}/../../../../../logic/semantics/integers"}}, "native-extensions": ["nat"]}}')
    r = subprocess.run([antt, "check", f"{t}/src"], capture_output=True, text=True); said = (r.stdout + r.stderr).splitlines()
    wrong = sorted({w.rstrip("`:") for l in said if ": note:" not in l and ": warning:" not in l for w in l.replace("`", " ").split() if w.startswith("case") and "_" in w})
    if len(sys.argv) > 3 and wrong:
        kinds = [richer.seen[int(w.split("_")[1], 16)] for w in wrong]; print({k: kinds.count(k) for k in set(kinds)})
    print(f"{count - len(wrong)} of {count} cases agree", *wrong[:40], sep="\n")
    if r.returncode and (not wrong or "SHOW" in os.environ): print("\n".join(l[:500] for l in said)[:6000])
    sys.exit(r.returncode)
