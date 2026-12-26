#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compares random loops built by -O3 for arm64 with rustc's: fuzz.py [PROGRAMS] [FIRST SEED]. Each program has loops over
slices and arrays of structs, with choices, loops inside, sums, ways out and overflow. One that differs is kept, and named.
rustc doesn't optimize here: with LLVM 23.1 its -O gives other results than its opt-level 1 for `o[i] = k; match
k.checked_mul(a[i]) { Some(y) => o[i] = y, None => continue }`."""
import os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
here = os.path.dirname(os.path.realpath(__file__))
count, first = int(sys.argv[1]) if len(sys.argv) > 1 else 40, int(sys.argv[2]) if len(sys.argv) > 2 else 0
WHOLE = "u8 i16 u16 i32 u32 i64 u64".split()
LOOPS, TYPES = 24, "u8 i16 u16 i32 i32 i32 u32 u32 i64 u64 f32 f64".split()
HEAD = """#![allow(unused, arithmetic_overflow)]
use std::hint::black_box;
fn mix(mut x: u64) -> u64 { x = x.wrapping_add(0x9e3779b97f4a7c15); x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9); x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb); x ^ (x >> 31) }
trait Bits: Copy { fn bits(self) -> u64; fn made(x: u64) -> Self; }
macro_rules! whole { ($($t:ty)*) => { $(impl Bits for $t { fn bits(self) -> u64 { self as u64 } fn made(x: u64) -> Self { if x % 9 == 0 { [<$t>::MAX, <$t>::MIN, <$t>::MAX - 1, 1 as $t][(x >> 8) as usize % 4] } else if x % 3 == 0 { (x >> 8) as $t } else { ((x >> 8) % 7) as $t } } })* } }
whole!(u8 i16 u16 i32 u32 i64 u64);
macro_rules! float { ($($t:ty)*) => { $(impl Bits for $t { fn bits(self) -> u64 { if self.is_nan() { 1 } else { self.to_bits() as u64 } } fn made(x: u64) -> Self { if x % 23 == 0 { [<$t>::NAN, <$t>::INFINITY, -0.0, 0.0][(x >> 8) as usize % 4] } else { ((x >> 8) % 400) as $t / 8.0 - 20.0 } } })* } }
float!(f32 f64);
#[inline(never)] fn called<T: Bits>(x: T) -> T { T::made(black_box(x.bits() % 1000)) }
"""

class Loop:
    def __init__(self, r, name, t, types):
        self.r, self.t, self.names, self.types, self.fields = r, t, 0, types, len(types)
        self.is_float = self.t[0] == "f"
        self.vars, self.name = ["k", "m"], name
        # Loads and stores that lie a little apart meet in some turns.
        self.shifts = [0] if r.random() < 0.6 else [0, 0, 0, 1, 2, r.randrange(3, 40)]
    def number(self):
        return f"({self.r.choice([0, 1, 2, 3, 5, 7, 100])}{'.0' if self.is_float else ''} as {self.t})"
    def at(self):
        s = self.r.choice(self.shifts); return "i" if s == 0 else f"i + {s}"
    def load(self):
        r = self.r; x = r.random()
        if x < 0.35: return f"{r.choice('ab')}[{self.at()}]"
        if x < 0.45: return f"o[{self.at()}]"
        if x < 0.8: k = r.randrange(self.fields); of = f"{r.choice('pq')}[{self.at()}].f{k}"; return of if self.types[k] == self.t else f"({of} as {self.t})"
        if x < 0.86: return f"w[i * {r.choice([2, 2, 3, 4])}{r.choice(['', ' + 1'])}]"
        return f"({r.choice(['u', 'v'])}[i] as {self.t})"
    def expr(self, d):
        r = self.r
        if d == 0 or r.random() < 0.15:
            x = r.random()
            return self.load() if x < 0.5 else r.choice(self.vars) if x < 0.85 else self.number()
        a, b = self.expr(d - 1), self.expr(d - 1); x = r.random()
        if x < 0.1: return f"(if {self.cond(d - 1)} {{ {a} }} else {{ {b} }})"
        if self.is_float: return r.choice([f"({a} + {b})", f"({a} - {b})", f"({a} * {b})", f"({a}) * ({a})", f"(-({a}))", f"({a}).abs()", f"({a}).max({b})" if 0 else f"({a} + {b})"])
        if x < 0.6: return f"({a}).wrapping_{r.choice(['add', 'sub', 'add', 'mul'])}({b})"
        if x < 0.8: return f"(({a}) {r.choice('&|^')} ({b}))"
        if x < 0.87: return f"(({a}) {r.choice(['<<', '>>'])} {r.randrange(8)})"
        if x < 0.92: return f"({a}).{r.choice(['max', 'min'])}({b})"
        if x < 0.935: return f"((({a}) {r.choice(['<', '>', '<='])} ({b})) as {self.t})"
        if x < 0.95: return f"(({a}) / ({r.choice([2, 3, 7, 10])}))"
        if x < 0.97: return f"(({a}) as {r.choice(['u8', 'i16', 'u32', 'i64'])} as {self.t})"
        # What fails here would end the program, so it is of small numbers.
        return f"((({a}) & 15) {r.choice(['+', '*'])} (({b}) & 7))"
    def cond(self, d):
        r = self.r; x = r.random()
        if x < 0.12: return r.choice(["n > 2", "n == 0", "m != k", "c.len() > n", "i % 2 == 0", "i < n"])
        return f"({self.expr(d)}) {r.choice(['<', '>', '==', '<=', '>=', '!='])} ({self.expr(d)})"
    def block(self, d, size):
        kept = len(self.vars); out = " ".join(self.statement(d) for _ in range(self.r.randint(1, size))); del self.vars[kept:]
        return "{ " + out + " }"
    def statement(self, d):
        r = self.r; x = r.random()
        if x < 0.2:
            self.names += 1; e = self.expr(2); self.vars.append(f"x{self.names}"); return f"let x{self.names}: {self.t} = {e};"
        if x < 0.42: return f"o[{self.at()}] = {self.expr(2)};"
        if x < 0.62: k = r.randrange(self.fields); return f"p[{self.at()}].f{k} = ({self.expr(2)}) as {self.types[k]};"
        if x < 0.76:
            s = r.choice(["s", "z"]); e = self.expr(2)
            if self.is_float: return r.choice([f"if {e} < {s} {{ {s} = {e}; }}", f"if {e} > {s} {{ {s} = {e}; }}", f"{s} = {s} + {e};"])
            return r.choice([f"{s} = {s}.wrapping_add({e});"] * 3 + [f"{s} = {s}.max({e});", f"{s} = {s}.min({e});", f"{s} ^= {e};", f"match {s}.checked_add({e}) {{ Some(y) => {s} = y, None => {r.choice(['break', 'return (s, z, i)'])} }}"])
        if x < 0.775: e = self.expr(2); return f"if {e} {r.choice(['<', '>'])} s {{ s = {e}; z = {r.choice(['i as T', self.load(), 'k'])}; }}"
        if x < 0.8 and not self.is_float: return f"match ({self.expr(1)}).checked_{r.choice(['add', 'sub', 'mul'])}({self.expr(1)}) {{ Some(y) => o[i] = y, None => {r.choice(['break', 'return (s, z, i)', 'continue'])} }}"
        if x < 0.92 and d > 0: return f"if {self.cond(1)} {self.block(d - 1, 2)}" + (f" else {self.block(d - 1, 2)}" if r.random() < 0.5 else "")
        if x < 0.96 and d > 0:
            self.names += 1; y = f"y{self.names}"; e = self.expr(1)
            by = f"{y} = {y} + c[t] * {self.expr(0)};" if self.is_float else f"{y} = {y}.wrapping_mul(3) ^ c[t];"
            self.vars.append(y); return f"let mut {y}: {self.t} = {e}; for t in 0..{r.choice(['c.len()', 'c.len()', 'n.min(c.len())'])} {{ {by} }}"
        if x > 0.975: v = r.choice(["s", "z"]); return f"if {self.cond(1)} {{ {v} = called({v}); }}"
        return f"if {self.cond(1)} {{ {r.choice(['break', 'continue', 'return (s, z, i)'])}; }}"
    def text(self):
        r, n = self.r, self.name
        head = r.choice(["for i in 0..len"] * 6 + ["for i in (0..len).rev()"] * 2 + ["for i in (0..len).step_by(2)", "for i in n..len"])
        body = " ".join(self.statement(2) for _ in range(r.randint(1, 4)))
        return f"""#[inline(never)] fn {n}(o: &mut [T], p: &mut [S{self.fields}], q: &[S{self.fields}], a: &[T], b: &[T], c: &[T], w: &[T], u: &[u8], v: &[i32], len: usize, k: T, m: T, n: usize) -> (T, T, usize) {{ let (mut s, mut z) = (k, m); {head} {{ {body} }} (s, z, len) }}
"""

def harness(types):
    fields = len(types); given = ", ".join(f"f{k}: {t}::made(mix(next().bits()))" if t != types[-1] else f"f{k}: next()" for k, t in enumerate(types)); told = "; ".join(f"h = mix(h ^ x.f{k}.bits())" for k in range(fields))
    return f"""#[derive(Clone, Copy)] struct S{fields} {{ {", ".join(f"f{k}: {t}" for k, t in enumerate(types))} }}
#[inline(never)] fn run{fields}(name: &str, go: fn(&mut [T], &mut [S{fields}], &[S{fields}], &[T], &[T], &[T], &[T], &[u8], &[i32], usize, T, T, usize) -> (T, T, usize)) {{ for turn in 0..60u64 {{ let mut at = turn * 1_000_003; let mut raw = || {{ at += 1; mix(at) }};
let len = [raw() % 12, raw() % 40, raw() % 90, raw() % 400][(turn % 4) as usize] as usize; let (n, few) = ((raw() % 9) as usize, raw() % 5); let small = turn % 3 == 0;
let mut next = || {{ let x = raw(); T::made(if small {{ (x % 1024) << 8 | 1 }} else {{ x }}) }}; let all = len + 44;
let mut o: Vec<T> = (0..all).map(|_| next()).collect(); let mut p: Vec<S{fields}> = (0..all).map(|_| S{fields} {{ {given} }}).collect(); let q: Vec<S{fields}> = (0..all).map(|_| S{fields} {{ {given} }}).collect();
let a: Vec<T> = (0..all).map(|_| next()).collect(); let b: Vec<T> = (0..all).map(|_| next()).collect(); let w: Vec<T> = (0..all * 4 + 2).map(|_| next()).collect(); let c: Vec<T> = (0..few).map(|_| next()).collect(); let (k, m) = (next(), next());
let u: Vec<u8> = (0..all as u64).map(|i| mix(i + turn) as u8).collect(); let v: Vec<i32> = (0..all as u64).map(|i| mix(i + turn) as i32 >> 7).collect();
let (s, z, i) = go(&mut o, &mut p, &q, &a, &b, &c, &w, &u, &v, len, k, m, n);
let mut h = mix(s.bits()) ^ z.bits() ^ i as u64; for x in &o {{ h = mix(h ^ x.bits()); }} for x in &p {{ {told}; }} println!("{{name}} {{turn}} {{len}} {{n}} {{few}} {{h:x}}"); }} }}
"""

def program(seed):
    r = random.Random(seed); t = r.choice(TYPES)
    # The fields are of one type or of several. The last has that of the loop.
    fields = [[t if t[0] == "f" or alike else r.choice(WHOLE) for _ in range(n - 1)] + [t] for n in r.sample([2, 3, 4, 5, 8, 11], 2) for alike in [r.random() < 0.5]]
    loops = [Loop(r, f"l{k}", t, r.choice(fields)) for k in range(LOOPS)]
    return HEAD + f"type T = {t};\n" + "".join(map(harness, fields)) + "".join(l.text() for l in loops) + "fn main() { " + " ".join(f'run{l.fields}("{l.name}", black_box({l.name}));' for l in loops) + " }\n"

def one(seed):
    at, text = f"{to}/s{seed}", program(seed)
    open(at + ".rs", "w").write(text)
    x = subprocess.run(["rustc", "--edition", "2024", "-C", "opt-level=0", "-C", "overflow-checks=on", "-A", "warnings", "-o", at + "-rust", at + ".rs"], capture_output=True)
    if x.returncode: return seed, "rustc refuses: " + next((l for l in x.stderr.decode().splitlines() if l.startswith("error")), "")
    y = subprocess.run([f"{here}/compile.sh", at + ".rs", at + "-rattle"], capture_output=True)
    if y.returncode: return seed, "rattle refuses: " + (y.stderr + y.stdout).decode()[-300:]
    a, b = (subprocess.run([at + k], capture_output=True, timeout=120) for k in ("-rust", "-rattle"))
    for k in ("-rust", "-rattle"): os.remove(at + k)
    if a.returncode == b.returncode and a.stdout == b.stdout: os.remove(at + ".rs"); return seed, None
    bad = sorted({x.split()[0].decode() for x, y in zip(a.stdout.splitlines(), b.stdout.splitlines()) if x != y})
    return seed, f"differs in {' '.join(bad) or 'how it ends'}, {len(a.stdout.splitlines())} {len(b.stdout.splitlines())} lines: {at}.rs"

to = os.environ.get("KEEP") or tempfile.mkdtemp(prefix="fuzz-"); os.makedirs(to, exist_ok=True)
with ThreadPoolExecutor(4) as pool: results = list(pool.map(one, range(first, first + count)))
bad = [(s, why) for s, why in results if why]
for s, why in bad[:30]: print(s, why)
print(f"{count - len(bad)} programs of {LOOPS} loops agree, {len(bad)} do not"); sys.exit(bool(bad))
