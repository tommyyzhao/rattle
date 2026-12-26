// SPDX-License-Identifier: Apache-2.0
// Doubles that go round a loop in registers, some of which can go two to a register, and products and sums of one lane.
// An argument says which loop, and from what.
use std::hint::black_box as bb;

fn bits(x: f64) -> u64 {
    if x.is_nan() { 7 } else { x.to_bits() }
}

fn mix(all: &[f64]) -> u64 {
    all.iter().fold(17, |h: u64, x| h.wrapping_mul(0x100_0000_01b3).rotate_left(5) ^ bits(*x))
}

#[derive(Clone, Copy)]
struct Body {
    at: [f64; 3],
    v: [f64; 3],
    m: f64,
}

/// Each two pull at each other.
#[inline(never)]
fn bodies(s: &mut [Body; 4], dt: f64, turns: usize) {
    let mut b = *s;
    for _ in 0..turns {
        for i in 0..4 {
            for j in i + 1..4 {
                let d = [b[i].at[0] - b[j].at[0], b[i].at[1] - b[j].at[1], b[i].at[2] - b[j].at[2]];
                let far = d[0] * d[0] + d[1] * d[1] + d[2] * d[2] + 0.01;
                let by = dt / (far * far.sqrt());
                for k in 0..3 {
                    b[i].v[k] -= d[k] * b[j].m * by;
                    b[j].v[k] += d[k] * b[i].m * by;
                }
            }
        }
        for one in &mut b {
            for k in 0..3 {
                one.at[k] += dt * one.v[k];
            }
        }
    }
    *s = b;
}

/// Six words that turn in planes: like lines, with the operands from different places.
#[inline(never)]
fn turned(s: [f64; 6], c: f64, d: f64, turns: usize) -> [f64; 6] {
    let [mut a, mut b, mut p, mut q, mut x, mut y] = s;
    for _ in 0..turns {
        (a, b) = (a * c - b * d, b * c + a * d);
        (p, q) = (p * c - q * d, q * c - p * d);
        (x, y) = (x * d + a, y * d + p);
    }
    [a, b, p, q, x, y]
}

/// Each two change places every turn.
#[inline(never)]
fn crossed(s: [f64; 8], c: f64, d: f64, turns: usize) -> [f64; 8] {
    let [mut a, mut b, mut p, mut q, mut x, mut y, mut z, mut w] = s;
    for _ in 0..turns {
        (a, b) = ((b + c) * d, (a + c) * d);
        (p, q) = ((p + a) * d, (q + b) * d);
        (x, y) = ((x + b) * d, (y + a) * d);
        (z, w) = ((w - p) * d, (z - q) * d);
    }
    [a, b, p, q, x, y, z, w]
}

/// Three go round among themselves.
#[inline(never)]
fn passed_on(s: [f64; 9], c: f64, turns: usize) -> [f64; 9] {
    let [mut a, mut b, mut e, mut p, mut q, mut r, mut x, mut y, mut z] = s;
    for _ in 0..turns {
        (a, b, e) = (b * c + 1.0, e * c + 1.0, a * c + 1.0);
        (p, q, r) = (p * c + a, q * c + b, r * c + e);
        (x, y, z) = (x - p * q, y - q * r, z - r * p);
    }
    [a, b, e, p, q, r, x, y, z]
}

/// Both take one word, which both also make.
#[inline(never)]
fn shared(s: [f64; 7], c: f64, turns: usize) -> [f64; 7] {
    let [mut a, mut b, mut p, mut q, mut x, mut y, mut w] = s;
    for _ in 0..turns {
        a += w * c;
        b += w * c;
        p += a * w;
        q += b * w;
        x -= p / w;
        y -= q / w;
        w = (a + b) * 0.125 + (x * x + y * y) * 0.001 + 1.5;
    }
    [a, b, p, q, x, y, w]
}

/// Words that the loop also stores, loads, and takes as integers.
#[inline(never)]
fn looked_at(o: &mut [f64], v: &[f64], s: [f64; 6], c: f64) -> ([f64; 6], u64) {
    let [mut a, mut b, mut p, mut q, mut x, mut y] = s;
    let mut h = 0u64;
    for i in 0..o.len().min(v.len()) {
        a = a * c + v[i];
        b = b * c + v[i];
        p -= a * a;
        q -= b * b;
        o[i] = q;
        x += p * o[i / 2];
        y += q * o[i / 2];
        h = h.rotate_left(7) ^ bits(p);
        if h & 3 == 0 {
            o[i] = b;
        }
    }
    ([a, b, p, q, x, y], h)
}

/// Lanes by one word of the same or another register, the first or the second.
#[inline(never)]
fn by_word(o: &mut [[f64; 2]], a: &[[f64; 2]], b: &[[f64; 2]]) {
    for ((o, a), b) in o.iter_mut().zip(a).zip(b) {
        let one = [a[0] * b[1], a[1] * b[1]];
        let two = [b[0] * a[0], b[1] * a[0]];
        let own = [a[0] * a[1], a[1] * a[1]];
        let sum = b[0] + b[1];
        *o = [one[0] + two[0] - own[0] * sum, one[1] + two[1] - own[1] * sum];
    }
}

/// The same with four floats and each word of a second four.
#[inline(never)]
fn by_float(o: &mut [[f32; 4]], a: &[[[f32; 4]; 4]], b: &[[f32; 4]]) {
    for ((o, a), b) in o.iter_mut().zip(a).zip(b) {
        let mut sum = [0f32; 4];
        for k in 0..4 {
            for j in 0..4 {
                sum[j] += a[k][j] * b[k];
            }
        }
        *o = sum;
    }
}

/// Products of two small matrices, again and again.
#[inline(never)]
fn powers(m: &mut [[f64; 2]; 2], by: &[[f64; 2]; 2], turns: usize) {
    for _ in 0..turns {
        let a = *m;
        for i in 0..2 {
            for j in 0..2 {
                m[i][j] = a[i][0] * by[0][j] + a[i][1] * by[1][j];
            }
        }
    }
}

/// Factors of one and differences to nothing, some of which change a 0.
#[inline(never)]
fn unchanged(s: [f64; 6], turns: usize) -> [f64; 6] {
    let [mut a, mut b, mut p, mut q, mut x, mut y] = s;
    let (one, none) = (1.0, 0.0);
    for _ in 0..turns {
        a = a * one - none;
        b = one * b / one;
        p = p + none;
        q = none - q;
        x = (x + a) * one;
        y = (y - b) * one;
    }
    [a, b, p, q, x, y]
}

/// A word made anew each turn that lanes take twice, with much between, so that its first register goes to others.
#[inline(never)]
fn far_apart(o: &mut [[f64; 4]], a: &[[f64; 4]], b: &[[f64; 4]], c: [f64; 4]) -> [f64; 4] {
    let mut t = c;
    for ((o, a), b) in o.iter_mut().zip(a).zip(b) {
        let s = a[0] * b[3] + t[1];
        let first = [a[0] * s, a[1] * s];
        let more = b[2] * c[0] + a[3];
        let less = b[1] * c[1] - a[2];
        let own = more * less + b[0];
        let twice = own + own;
        let last = [b[0] * s, b[1] * s];
        let sums = [a[2] * own, a[3] * own];
        *o = [first[0] + more, first[1] + less, last[0] - sums[0], last[1] - sums[1]];
        t = [(t[1] + first[0]) * 0.5, (t[2] - last[1]) * 0.5, (t[3] + twice) * 0.25, (t[0] + own) * 0.25];
    }
    t
}

fn main() {
    let case: usize = std::env::args().nth(1).unwrap().parse().unwrap();
    let (which, from) = (case / 8, case % 8);
    let mut seed = 0x9E37_79B9_7F4A_7C15u64.wrapping_mul(case as u64 + 1);
    let mut next = || {
        seed ^= seed << 13;
        seed ^= seed >> 7;
        seed ^= seed << 17;
        (seed >> 40) as f64 / 65536.0 - 128.0
    };
    let v: Vec<f64> = (0..256).map(|_| next() / 64.0).collect();
    for turns in [0, 1, 2, 3, 7, 40, 113] {
        let (c, d) = (bb(v[200] * 0.25), bb(v[201] * 0.25));
        let some = |n: usize| -> &[f64] { &v[from * 5 + n..] };
        let found = match which {
            0 => {
                let one = |k: usize| Body {
                    at: some(k * 7)[..3].try_into().unwrap(),
                    v: some(k * 7 + 3)[..3].try_into().unwrap(),
                    m: some(k * 7 + 6)[0],
                };
                let mut s = [one(0), one(1), one(2), one(3)];
                bodies(&mut s, bb(0.01), bb(turns));
                s.iter().fold(1, |h: u64, b| h.rotate_left(9) ^ mix(&b.at) ^ mix(&b.v).rotate_left(3))
            }
            1 => mix(&turned(some(0)[..6].try_into().unwrap(), c, d, bb(turns))),
            2 => mix(&crossed(some(0)[..8].try_into().unwrap(), c, d, bb(turns))),
            3 => mix(&passed_on(some(0)[..9].try_into().unwrap(), c, bb(turns))),
            4 => mix(&shared(some(0)[..7].try_into().unwrap(), c, bb(turns))),
            5 => {
                let mut o = vec![0.5; turns];
                let (s, h) = looked_at(&mut o, bb(&v), some(0)[..6].try_into().unwrap(), c);
                mix(&s) ^ h ^ mix(&o).rotate_left(11)
            }
            6 => {
                let a: Vec<[f64; 2]> = some(0).chunks_exact(2).take(turns).map(|c| c.try_into().unwrap()).collect();
                let b: Vec<[f64; 2]> = some(9).chunks_exact(2).take(turns).map(|c| c.try_into().unwrap()).collect();
                let mut o = a.clone();
                by_word(&mut o, bb(&a), bb(&b));
                mix(&o.concat())
            }
            7 => {
                let f: Vec<f32> = v.iter().map(|x| *x as f32).collect();
                let b: Vec<[f32; 4]> = f[from..].chunks_exact(4).map(|c| c.try_into().unwrap()).collect();
                let a: Vec<[[f32; 4]; 4]> = b.chunks_exact(4).map(|c| c.try_into().unwrap()).collect();
                let mut o = vec![[0f32; 4]; turns];
                by_float(&mut o, bb(&a), bb(&b));
                mix(&o.concat().iter().map(|x| *x as f64).collect::<Vec<_>>())
            }
            8 => {
                let mut m = [[v[from], v[from + 1]], [v[from + 2], v[from + 3]]];
                powers(&mut m, bb(&[[c, d], [d, v[from + 9] * 0.25]]), bb(turns));
                mix(&m.concat())
            }
            9 => {
                let a: Vec<[f64; 4]> = some(0).chunks_exact(4).take(turns).map(|c| c.try_into().unwrap()).collect();
                let b: Vec<[f64; 4]> = some(6).chunks_exact(4).take(turns).map(|c| c.try_into().unwrap()).collect();
                let mut o = a.clone();
                let t = far_apart(&mut o, bb(&a), bb(&b), bb([c, d, d, c]));
                mix(&o.concat()) ^ mix(&t).rotate_left(1)
            }
            _ => {
                let mut s: [f64; 6] = some(0)[..6].try_into().unwrap();
                s[from % 6] = if from % 2 == 0 { -0.0 } else { 0.0 };
                s[(from + 2) % 6] = if from % 3 == 0 { -0.0 } else { f64::INFINITY };
                mix(&unchanged(s, bb(turns)))
            }
        };
        println!("{turns} {found:x}");
    }
}
