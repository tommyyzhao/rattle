# Random words of the instructions in `../src/Richer.antt`, each kind with every form that the model has.
import random

def cases(value, usable, float_bits, only=None):
    f = random.getrandbits; pick = random.choice
    def case():
        x = [f"{value():x}" for _ in range(30)]; v = [f"{value():016x}{value():016x}" for _ in range(32)]
        k = pick(only or KINDS); s = f(1); S = s << 31; bits = 64 if s else 32
        g = lambda: pick(usable + [31]); u = lambda: pick(usable); V = lambda: random.randrange(32)
        d, n, m, a = g(), g(), g(), g(); R = lambda w, d, n, m: w | m << 16 | n << 5 | d
        off = lambda: pick([i for i in range(-200, 200) if i])
        small = lambda width: pick([0, 1, width - 1, random.randrange(width)])
        lanes = lambda size: "".join(f"{pick([0, 1, 2**(size*4-1), 2**(size*4-1)-1, 2**(size*4)-1, f(size*4), f(size*4), f(size*4)]):0{size}x}" for _ in range(32 // size))
        def floats(double, *rs):
            for r in rs: v[r] = "".join(f"{float_bits(True):016x}" if double else f"{float_bits(False):08x}{float_bits(False):08x}" for _ in range(2))
        if k == "bitwise": w = R(0x0A000000 | S | f(2) << 29 | f(2) << 22 | f(1) << 21 | small(bits) << 10, d, n, m)
        elif k == "constant":
            while True:
                N, imms = (f(1) if s else 0), f(6); t = N << 6 | (~imms & 63)
                if t < 2: continue
                lv = (1 << t.bit_length() - 1) - 1
                if imms & lv != lv: break
            o = f(2); w = 0x12000000 | S | o << 29 | N << 22 | (f(6) if s else f(5)) << 16 | imms << 10 | n << 5 | (d if o == 3 else u())
        elif k == "sum": w = R(0x0B000000 | S | f(2) << 29 | random.randrange(3) << 22 | small(bits) << 10, d, n, m)
        elif k == "half": c = f(1); w = R(0x0B204000 | S | f(1) << 30 | c << 29 | f(1) << 15, d if c else u(), u(), m)
        elif k == "sumi": c = f(1); w = 0x11000000 | S | f(1) << 30 | c << 29 | f(1) << 22 | f(12) << 10 | u() << 5 | (d if c else u())
        elif k == "carry": w = R(0x1A000000 | S | f(2) << 29, d, n, m)
        elif k == "movw": w = 0x12800000 | S | pick([0, 2, 3]) << 29 | random.randrange(4 if s else 2) << 21 | f(16) << 5 | d
        elif k == "field": w = 0x13000000 | S | random.randrange(3) << 29 | s << 22 | small(bits) << 16 | small(bits) << 10 | n << 5 | d
        elif k == "extract": w = R(0x13800000 | S | s << 22 | small(bits) << 10, d, n, m)
        elif k == "shift": w = R(0x1AC02000 | S | f(2) << 10, d, n, m)
        elif k == "div": w = R(0x1AC00800 | S | f(1) << 10, d, n, m)
        elif k == "madd": w = R(0x1B000000 | S | f(1) << 15 | a << 10, d, n, m)
        elif k == "long": w = R(pick([0x9B200000, 0x9BA00000]) | a << 10, d, n, m)
        elif k == "high": w = R(pick([0x9B407C00, 0x9BC07C00]), d, n, m)
        elif k == "turn": w = pick([0x5AC00000 | S, 0x5AC01000 | S, 0xDAC00C00, 0x5AC00800]) | n << 5 | d
        elif k == "select": w = R(0x1A800000 | S | f(1) << 30 | f(4) << 12 | f(1) << 10, d, n, m)
        elif k == "ccmpi": w = 0x7A400800 | S | f(4) << 12 | f(4) | f(5) << 16 | n << 5
        elif k == "rmif": w = 0xBA000400 | f(6) << 15 | f(4) | n << 5
        elif k == "adrp": i = f(21); w = 0x90000000 | (i & 3) << 29 | (i >> 2) << 5 | d
        elif k == "call": w = 0x94000000 | off() % 2**26
        elif k == "jump": n = u(); x[n] = f"C+{pick([i for i in range(500) if i != 256])}"; w = pick([0xD63F0000, 0xD65F0000]) | n << 5
        elif k == "cbz":
            if n < 30 and f(1): x[n] = pick(["0", "100000000"])
            w = 0x34000000 | S | (off() % 2**19) << 5 | n
        elif k == "move":
            simd = f(1); n = u(); log = random.randrange(5 if simd else 4); at = random.randrange(80, 150); x[n] = f"D+{at}"
            t = V() if simd else g()
            if simd: base = 0x3C000000 | (log % 4) << 30 | (f(1) | (2 if log == 4 else 0)) << 22
            else:
                opc = pick([0, 1, 2, 3] if log < 2 else [0, 1, 2] if log == 2 else [0, 1]); base = 0x38000000 | log << 30 | opc << 22
            how = random.randrange(5)
            if how < 2: w = base | 0x01000000 | random.randrange(0, (96 >> log) if log < 4 else 5) << 10 | n << 5 | t
            elif how == 2:
                i = pick([r for r in usable if r != n]); e = f(1); by = random.randrange(-40, 60) // ((1 << log) if e else 1); x[i] = f"{by % 2**64:x}"
                w = base | 0x00206800 | i << 16 | e << 12 | n << 5 | t
            else:
                mode = pick([0, 1, 3])
                if mode and t == n and not simd: t = pick([r for r in usable if r != n])
                w = base | (random.randrange(-70, 90) % 512) << 12 | mode << 10 | n << 5 | t
        elif k == "order": log = f(2); n = u(); x[n] = f"D+{random.randrange(64, 180) >> log << log}"; w = pick([0x08DFFC00, 0x089FFC00]) | log << 30 | n << 5 | g()
        elif k == "prfm": w = 0xF9800000 | u() << 5
        else:
            d, n, m, D = V(), V(), V(), f(1); T = D << 22; sz = f(2); size = 2 << sz
            v[n], v[m] = lanes(size), lanes(size)
            if random.random() < .2: v[m] = v[n]
            if k in ("fccmp", "f2i", "flanes", "flane1", "fmla", "f2ilane"): floats(D, d, n, m)
            if k == "fccmp": w = R(0x1E200400 | T | f(4) << 12 | f(4), 0, n, m)
            elif k == "i2f": w = 0x1E220000 | S | T | g() << 5 | d
            elif k == "f2i": w = 0x1E380000 | S | T | n << 5 | g()
            elif k == "fmovw": w = 0x1E270000 | g() << 5 | d
            elif k == "lanes":
                o, all_sizes = pick([(0x0E208400, 1), (0x2E208400, 1), (0x0E209C00, 0), (0x2E208C00, 1), (0x0E203400, 1), (0x2E203400, 1), (0x0E206C00, 0), (0x0E206400, 0), (0x2E206C00, 0), (0x2E206400, 0), (0x0E200C00, 1), (0x2E200C00, 1), (0x0E202C00, 1), (0x2E202C00, 1), (0x2E207400, 0)])
                q = f(1) if sz < 3 else 1
                if not all_sizes and sz == 3: sz, size = 2, 8
                w = R(o | q << 30 | sz << 22, d, n, m)
            elif k == "shl":
                v[m] = "".join(f"{f(4 * size - 8) if size > 2 else 0:0{size - 2}x}"[:size - 2] + f"{pick([f(8), f(4), 256 - f(4), 4 * size, 256 - 4 * size, 64, 192]) % 256:02x}" for _ in range(32 // size))
                w = R(pick([0x4E204400, 0x6E204400]) | sz << 22, d, n, m)
            elif k == "mix": w = R(0x4E000000 | sz << 22 | pick([0x3800, 0x7800, 0x1800, 0x5800, 0x2800, 0x6800]), d, n, m)
            elif k == "addp": w = R(0x4EA0BC00, d, n, m)
            elif k == "tbl": v[m] = "".join(f"{pick([f(4), f(4), f(8)]):02x}" for _ in range(16)); w = R(0x4E000000, d, n, m)
            elif k == "ext": w = R(0x6E000000 | f(4) << 11, d, n, m)
            elif k == "whole": w = R(pick([0x0E201C00, 0x0E601C00, 0x0EA01C00, 0x2E201C00, 0x2E601C00]) | f(1) << 30, d, n, m)
            elif k == "alone": w = pick([0x6E205800, 0x4E20B800 | sz << 22, 0x6E20B800 | sz << 22, 0x4EA00800, 0x4E71B800, 0x0E023C00]) | n << 5 | d
            elif k == "pairs": w = 0x6E202800 | min(sz, 2) << 22 | n << 5 | d
            elif k == "cut": w = pick([0x0E212800, 0x0E214800, 0x2E214800, 0x2E212800]) | f(1) << 30 | min(sz, 2) << 22 | n << 5 | d
            elif k == "longs": w = R(pick([0x0E20C000, 0x2E20C000]) | f(1) << 30 | min(sz, 2) << 22, d, n, m)
            elif k == "grow": w = pick([0x0F00A400, 0x2F00A400]) | f(1) << 30 | (8 << min(sz, 2)) << 16 | n << 5 | d
            elif k == "shifti":
                es = 8 << sz; w = pick([0x4F005400 | (es + small(es)) << 16, 0x6F000400 | (es + small(es)) << 16, 0x4F000400 | (es + small(es)) << 16]) | n << 5 | d
            elif k == "dup": w = pick([0x4E000400 | (random.randrange(16 >> sz) << sz + 1 | 1 << sz) << 16 | n << 5, 0x4E080C00 | g() << 5]) | d
            elif k == "ins": w = 0x6E000400 | (random.randrange(16 >> sz) << sz + 1 | 1 << sz) << 16 | random.randrange(16 >> sz) << sz << 11 | n << 5 | d
            elif k == "movi": w = pick([0x0F00E400, 0x0F000400, 0x0F006400]) | f(1) << 30 | f(3) << 16 | f(5) << 5 | d
            elif k == "flanes": w = R(pick([0x4E20D400, 0x4EA0D400, 0x6E20DC00, 0x6E20FC00, 0x4E20E400, 0x6E20E400, 0x6EA0E400]) | T, d, n, m)
            elif k == "fmla": w = R(0x4E20CC00 | T, d, n, m)
            elif k == "flane1": w = pick([0x6EA1F800, 0x4E218800, 0x4E219800, 0x4EA18800, 0x4EA19800]) | T | n << 5 | d
            elif k == "f2ilane": w = 0x4EA1B800 | T | n << 5 | d
            elif k == "i2flane": w = 0x4E21D800 | T | n << 5 | d
            elif k == "fcvtl": floats(False, n); w = 0x0E617800 | n << 5 | d
            elif k == "fcvtn": floats(True, n); w = 0x0E616800 | n << 5 | d
        seen[w] = k
        return f"{w:x} {f(4):x} " + " ".join(x + v)
    return case
seen = {}
KINDS = """bitwise bitwise constant constant sum sum half sumi sumi carry movw field field field extract shift div madd long high turn turn
    select ccmpi rmif adrp call jump cbz move move move move move order prfm fccmp i2f f2i fmovw lanes lanes lanes lanes lanes shl shl mix mix
    addp tbl ext whole whole alone alone pairs cut cut longs grow shifti shifti dup ins movi flanes flanes fmla flane1 f2ilane i2flane fcvtl fcvtn""".split()
