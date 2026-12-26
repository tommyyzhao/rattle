// Loops that random ones from fuzz.py come down to, which were compiled wrongly at some time. The first argument picks a
// loop, then the numbers.
use std::hint::black_box as bb;

fn mix(mut x: u64) -> u64 {
    x = x.wrapping_add(0x9e3779b97f4a7c15);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

#[inline(never)]
fn only_adds(k: i16, len: usize, c: &[i16]) -> (i16, i16) {
    let mut s = k;
    for _ in 0..len {
        s = s.wrapping_add(k);
        for _ in 0..c.len() {}
    }
    (s, k)
}

#[inline(never)]
fn stores_seldom(o: &mut [u8], a: &[u8], k: u8, m: u8, len: usize) -> (u8, u8) {
    let mut s = k;
    for i in 0..len {
        if k < (a[i] & m) {
            o[i] = k;
        }
        s = s.wrapping_add(k);
    }
    (s, m)
}

#[inline(never)]
fn adds_where_less(q: &[[u16; 5]], a: &[u16], b: &[u16], k: u16, len: usize) -> (u16, u16) {
    let mut s = k;
    for i in 0..len {
        if (k | q[i][0]) <= a[i] {
            s = s.wrapping_add(b[i]);
        }
    }
    (s, k)
}

#[inline(never)]
fn adds_either(a: &[u8], b: &[u8], o: &[u8], k: u8, len: usize) -> (u8, u8) {
    let mut s = k;
    for i in 0..len {
        s = s.wrapping_add(if k == a[i].max(b[i]) { k } else { a[i].wrapping_sub(o[i]) });
    }
    (s, k)
}

#[inline(never)]
fn adds_masked(q: &[[u16; 3]], o: &[i16], k: i16, m: i16, len: usize) -> (i16, i16) {
    let mut s = k;
    for i in 0..len {
        s = s.wrapping_add(k & (if k == q[i][1] as i16 { o[i + 7] } else { m }));
    }
    (s, m)
}
#[derive(Clone, Copy)]
struct S {
    a: u16,
    b: i32,
    f: u64,
    g: u16,
}

#[inline(never)]
fn keeps_either(p: &mut [S], q: &[S], a: &[i64], k: i64, m: i64, len: usize) {
    for i in 0..len {
        p[i].f = ((if m <= q[i].g as i64 { a[i] } else { k }) | k) as u64;
    }
}

#[inline(never)]
fn adds_wide(o: &mut [f64], q: &[[f64; 5]], u: &[u8], c: &[f64], k: f64, len: usize) {
    for i in 0..len {
        let mut y = u[i] as f64;
        for t in 0..c.len() {
            y = y + c[t];
        }
        o[i] = k + (q[i][4] + y);
    }
}

#[inline(never)]
fn stores_twice(o: &mut [u32], p: &mut [[u32; 5]], w: &[u32], a: &[u32], c: &[u32], k: u32, n: usize, len: usize) {
    for i in n..len {
        let mut y = k.wrapping_add(a[i]);
        for t in 0..n.min(c.len()) {
            y ^= c[t];
        }
        p[i][0] = y;
        o[i] = w[i * 2];
        o[i] = k;
    }
}

#[inline(never)]
fn stores_ahead(o: &mut [i32], p: &mut [[i32; 3]], u: &[u8], a: &[i32], c: &[i32], k: i32, n: usize, len: usize) {
    for i in 0..len {
        o[i + 15] = u[i] as i32;
        let mut y = a[i];
        for t in 0..n.min(c.len()) {
            y ^= c[t];
        }
        p[i + 15][1] = k;
        o[i] = (p[i + 15][2] ^ k).wrapping_sub(k.wrapping_add(y));
    }
}

#[inline(never)]
fn stores_again(o: &mut [u16], q: &[[u16; 8]], k: u16, len: usize) {
    for i in 0..len {
        let x = k.wrapping_mul(q[i][3]) ^ k;
        o[i] = k;
        match (x << 1).checked_sub(k) {
            Some(y) => o[i] = y,
            None => continue,
        }
    }
}

fn main() {
    let case: usize = std::env::args().nth(1).map_or(0, |a| a.parse().unwrap());
    let both = |a: u64, b: u64| mix(a) ^ b;
    let sum = |v: &mut dyn Iterator<Item = u64>| v.fold(7u64, |h, x| mix(h ^ x));
    for turn in (case % 8 * 40) as u64..(case % 8 * 40 + 40) as u64 {
        let mut at = turn * 100_003;
        let mut r = || {
            at += 1;
            mix(at)
        };
        let len = (r() % [12, 40, 90, 400][(turn % 4) as usize]) as usize & if turn % 8 < 4 { !15 } else { !0 };
        let (n, few, all, small) = ((r() % 9) as usize, (r() % 5) as usize, len + 44, turn % 3 == 0);
        let mut x = || {
            let x = r();
            if small || x % 3 != 0 {
                x >> 8 & 7
            } else if x % 9 == 0 {
                u64::MAX - (x >> 60)
            } else {
                x >> 8
            }
        };
        let (k, m) = (x(), x());
        let v: Vec<u64> = (0..all * 8).map(|_| x()).collect();
        let bytes: Vec<u8> = v.iter().map(|x| *x as u8).collect();
        let shorts: Vec<u16> = v.iter().map(|x| *x as u16).collect();
        let signed: Vec<i16> = v.iter().map(|x| *x as i16).collect();
        let ints: Vec<i32> = v.iter().map(|x| *x as i32).collect();
        let words: Vec<u32> = v.iter().map(|x| *x as u32).collect();
        let longs: Vec<i64> = v.iter().map(|x| *x as i64).collect();
        let floats: Vec<f64> = v.iter().map(|x| (*x % 1000) as f64 / 8.0).collect();
        let found = match case / 8 {
            0 => {
                let (a, b) = only_adds(bb(k as i16), bb(len), &signed[..few]);
                both(a as u64, b as u64)
            }
            1 => {
                let mut o = bytes.clone();
                let (a, b) = stores_seldom(&mut o, &bytes[all..], bb(k as u8), bb(m as u8), bb(len));
                sum(&mut o.iter().map(|x| *x as u64)) ^ both(a as u64, b as u64)
            }
            2 => {
                let q: Vec<[u16; 5]> = shorts.chunks_exact(5).map(|c| c.try_into().unwrap()).collect();
                {
                    let (a, b) = adds_where_less(&q, &shorts[3..], &shorts[9..], bb(k as u16), bb(len));
                    both(a as u64, b as u64)
                }
            }
            3 => {
                let (a, b) = adds_either(&bytes, &bytes[3..], &bytes[70..], bb(k as u8), bb(len));
                both(a as u64, b as u64)
            }
            4 => {
                let q: Vec<[u16; 3]> = shorts.chunks_exact(3).map(|c| c.try_into().unwrap()).collect();
                {
                    let (a, b) = adds_masked(&q, &signed, bb(k as i16), bb(m as i16), bb(len));
                    both(a as u64, b as u64)
                }
            }
            5 => {
                let q: Vec<S> =
                    v.chunks_exact(4).map(|c| S { a: c[0] as u16, b: c[1] as i32, f: c[2], g: c[3] as u16 }).collect();
                let mut p = q.clone();
                keeps_either(&mut p, &q, &longs, bb(k as i64), bb(m as i64), bb(len));
                sum(&mut p.iter().map(|x| x.f ^ x.g as u64 ^ x.b as u64 ^ x.a as u64))
            }
            6 => {
                let q: Vec<[f64; 5]> = floats.chunks_exact(5).map(|c| c.try_into().unwrap()).collect();
                let mut o = floats.clone();
                adds_wide(&mut o, &q, &bytes, &floats[..few], bb(k as u8 as f64), bb(len));
                sum(&mut o.iter().map(|x| x.to_bits()))
            }
            7 => {
                let mut p: Vec<[u32; 5]> = words.chunks_exact(5).map(|c| c.try_into().unwrap()).collect();
                let mut o = words.clone();
                stores_twice(&mut o, &mut p, &words, &words[8..], &words[..few], bb(k as u32), bb(n), bb(len));
                sum(&mut o.iter().chain(p.iter().flatten()).map(|x| *x as u64))
            }
            8 => {
                let q: Vec<[u16; 8]> = shorts.chunks_exact(8).map(|c| c.try_into().unwrap()).collect();
                let mut o = shorts.clone();
                stores_again(&mut o, &q, bb(k as u16), bb(len));
                sum(&mut o.iter().map(|x| *x as u64))
            }
            _ => {
                let mut p: Vec<[i32; 3]> = ints.chunks_exact(3).map(|c| c.try_into().unwrap()).collect();
                let mut o = ints.clone();
                stores_ahead(&mut o, &mut p, &bytes, &ints[8..], &ints[..few], bb(k as i32), bb(n), bb(len));
                sum(&mut o.iter().chain(p.iter().flatten()).map(|x| *x as u64))
            }
        };
        println!("{turn} {len} {n} {few} {found:x}");
    }
}
