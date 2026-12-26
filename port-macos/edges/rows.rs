// Loops over arrays of structs, and others whose lanes lie apart. As in falls.rs, those that leave without a panic show
// what they have written, and what they store may lie at any distance from what they load. The first argument picks a type,
// then a loop, then the numbers.
use std::hint::black_box;

fn mix(mut x: u64) -> u64 {
    x = x.wrapping_add(0x9e3779b97f4a7c15);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

const LOOPS: usize = 52;
const PLACES: usize = 6;

macro_rules! loops {
    ($name:ident, $t:ty, $wide:ty) => {
        mod $name {
            use super::*;
            #[derive(Clone, Copy)] struct R2 { x: $t, y: $t }
            #[derive(Clone, Copy)] struct R3 { x: $t, y: $t, z: $t }
            #[derive(Clone, Copy)] struct R4 { x: $t, y: $t, z: $t, w: $t }

            /// Gives two numbers, and the turn that the loop left by.
            #[inline(never)] fn one(p: &mut [R2], q: &mut [R3], r: &mut [R4], d: &mut [$t], a: &[$t], w: usize, k: $t, which: usize) -> ($wide, $wide, usize) {
                let (mut s, mut t) = (0 as $wide, 0 as $wide);
                let n = p.len();
                match which {
                    0 => { let mut x = 0 as $t; for v in p.iter() { x += v.x; } s = x as $wide; },
                    1 => { let (mut x, mut y) = (0 as $t, 0 as $t); for v in q.iter() { x += v.x; y += v.z; } s = x as $wide; t = y as $wide; },
                    2 => for v in p.iter_mut() { v.x += k; v.y -= k; },
                    3 => for v in p.iter_mut() { v.x += k; },
                    4 => for v in r.iter_mut() { v.y = v.x * 2 + 1; },
                    5 => for v in p.iter_mut() { let x = v.x; v.x = v.y; v.y = x; },
                    6 => for v in r.iter_mut() { if v.x > k { v.z = v.x - k; } },
                    7 => for (o, v) in d.iter_mut().zip(p.iter()) { *o = v.x - v.y; },
                    8 => { let (x, y) = d.split_at_mut(n); for ((x, y), v) in x.iter_mut().zip(y).zip(p.iter()) { *x = v.x; *y = v.y; } },
                    9 => for ((v, x), y) in p.iter_mut().zip(a).zip(d.iter()) { *v = R2 { x: *x, y: *y }; },
                    10 => for (u, v) in q.iter_mut().zip(p.iter()) { u.x = v.y; u.z = v.x; },
                    11 => for v in r.iter_mut() { v.x += k; v.y += v.x; v.w = v.y; },
                    12 => for i in 0..n - w { p[i + w].x = p[i].x + k; },
                    13 => for i in 0..n - w { p[i].y = p[i + w].x + k; p[i].x = k; },
                    14 => for v in p.iter_mut().rev() { v.y = v.x + k; },
                    15 => { s = p.iter().map(|v| v.x).max().unwrap_or(k) as $wide; t = p.iter().map(|v| v.y).min().unwrap_or(k) as $wide; },
                    16 => { let (mut x, mut y) = (k, k); for v in r.iter() { x = x.max(v.y); y = y.min(v.w); } s = x as $wide; t = y as $wide; },
                    17 => s = r.iter().filter(|v| v.y == k).count() as $wide,
                    18 => for v in q.iter_mut() { v.x += k; v.z += k; },
                    19 => for v in r.iter() { s += v.x as $wide * v.w as $wide; },
                    20 => for i in 0..a.len() / 2 { d[i] = a[2 * i] + a[2 * i + 1]; },
                    21 => for i in 0..a.len() / 4 { d[4 * i + 1] = a[4 * i] + k; },
                    22 => for i in 0..a.len() / 3 { d[i] = a[3 * i] + a[3 * i + 2]; },
                    23 => for (i, v) in r.iter_mut().enumerate() { match v.x.checked_add(v.y) { Some(z) => v.z = z, None => return (s, t, i) } },
                    24 => for (i, v) in p.iter_mut().enumerate() { match v.x.checked_sub(v.y) { Some(z) => v.x = z, None => return (s, t, i) } },
                    25 => for (i, v) in q.iter_mut().enumerate() { let Some(x) = v.x.checked_add(k) else { return (s, t, i) }; let Some(y) = v.y.checked_add(x) else { return (s, t, i) }; v.y = y; v.x = x; },
                    26 => for (i, v) in r.iter().enumerate() { let Some(x) = v.x.checked_mul(v.z) else { return (s, t, i) }; d[i] = x; },
                    27 => for v in p.iter_mut() { v.x = v.x.wrapping_add(v.y); v.y = v.y.wrapping_mul(3); },
                    28 => for v in r.iter_mut() { v.x = v.x.wrapping_add(k); v.y = v.y.wrapping_add(k); v.z = v.z.wrapping_add(k); v.w = v.w.wrapping_add(k); },
                    29 => { let mut x = k; for v in r.iter() { x = x.wrapping_add(v.z); } s = x as $wide; },
                    30 => for i in 0..(d.len() - w) / 3 { d[2 * i + w] = d[3 * i].wrapping_add(k); },
                    31 => for i in 0..(d.len() - w) / 3 { d[3 * i + w] = d[2 * i].wrapping_add(k); },
                    32 => for i in 0..(d.len() - w) / 4 { d[4 * i + w] = d[i].wrapping_add(k); },
                    33 => for i in 0..(d.len() - w) / 4 { d[i] = d[4 * i + w].wrapping_sub(k); },
                    34 => for v in p.iter_mut() { if v.x > v.y { let x = v.x; v.x = v.y; v.y = x; } },
                    35 => for (u, v) in r.iter_mut().zip(q.iter()) { u.w = v.x.wrapping_mul(v.y).wrapping_add(v.z); u.x = v.z ^ v.x; },
                    36 => for v in r.iter() { if v.x == k { s += v.y as $wide; } else { t += v.z as $wide; } },
                    37 => for i in 0..n { let v = p[i]; if i < a.len() { d[i] = a[i] + v.y; } },
                    38 => for v in q.iter_mut().rev() { v.y = v.x.wrapping_sub(v.z); },
                    39 => for v in r.iter_mut() { v.z = 0 as $t; v.x = k; },
                    40 => { let (mut x, mut y, mut z) = (k, k, k); for v in q.iter() { x = x.min(v.x); y = y.max(v.y); z = z.wrapping_add(v.z); } s = x as $wide + y as $wide; t = z as $wide; },
                    41 => { let mut x = k; for i in 0..n { if p[i].x >= x { x = p[i].x; } s += x as $wide; } },
                    42 => for v in p.iter_mut() { v.x = v.x / 3 as $t; v.y = v.y % 7 as $t; },
                    43 => for v in r.iter_mut() { v.x = !v.y; v.w = v.w & v.z | v.x; },
                    44 => for i in 0..n { r[i].x = q[i].y.wrapping_add(k); q[i].y = r[i].w; },
                    45 => for v in r.iter_mut() { v.x = v.x >> 1; v.y = v.y << 1; },
                    // What a store leaves is loaded by the next turn.
                    46 => for i in 1..n { p[i].x = p[i - 1].y.wrapping_add(p[i].x); p[i].y = p[i].x; },
                    47 => for i in (0..n).rev() { d[i] = r[i].y.wrapping_add(k); },
                    48 => for v in r.iter_mut().rev() { v.z = v.x ^ k; },
                    49 => for i in (0..n).rev() { r[i].y = p[i].x ^ k; r[i].z = p[i].y; },
                    50 => for v in p.iter_mut() { v.x = k; v.y = v.x.wrapping_add(v.y); v.x = v.y; },
                    _ => for i in 0..a.len() / 8 { d[i] = a[i * 8 + 7].wrapping_sub(a[i * 8 + 2]); },
                }
                (s, t, n)
            }

            pub fn run(which: usize, place: usize) {
                let r = |i: u64| mix(i + (which * 64 + place) as u64 * 100_003);
                for turn in 0..160u64 {
                    let n = (r(turn * 7) % if turn % 4 == 0 { 300 } else { 70 }) as usize;
                    // A sum of bytes has little room.
                    let n = if which < 2 && size_of::<$t>() == 1 { n % 62 } else { n };
                    let w = match turn % 3 { 0 => r(turn * 7 + 1) as usize % 6, 1 => r(turn * 7 + 1) as usize % 70, _ => r(turn * 7 + 1) as usize % (n + 1) }.min(n);
                    let is_free = matches!(which, 5 | 8 | 9 | 10 | 15 | 16 | 17 | 27..=35 | 38..=40 | 42..=51);
                    let at = |i: u64| if is_free && turn % 2 == 0 { (r(turn * 5000 + i)) as $t } else { (r(turn * 5000 + i) % 5) as $t };
                    let mut nth = 0;
                    let mut next = || { nth += 1; at(nth) };
                    let mut p: Vec<R2> = (0..n).map(|_| R2 { x: next(), y: next() }).collect();
                    let mut q: Vec<R3> = (0..n).map(|_| R3 { x: next(), y: next(), z: next() }).collect();
                    let mut v: Vec<R4> = (0..n).map(|_| R4 { x: next(), y: next(), z: next(), w: next() }).collect();
                    let a: Vec<$t> = (0..n).map(|_| next()).collect();
                    let mut d: Vec<$t> = (0..2 * n + w).map(|_| next()).collect();
                    let k = (r(turn * 7 + 4) % 4) as $t;
                    if which == 2 { for v in &mut p { v.y += 4 as $t; } }
                    if matches!(which, 7 | 24) { for v in &mut p { v.x += 4 as $t; } }
                    // Some turn fails, wherever it is. That may end the program, so then it is the last call.
                    if (matches!(which, 23..=26) && turn % 5 != 0 || turn == 159) && n > 0 {
                        let at = r(turn * 7 + 2) as usize % n;
                        let (most, least) = (<$t>::MAX, <$t>::MIN);
                        match r(turn * 7 + 3) % 5 {
                            0 => { p[at].x = most; q[at].x = most; v[at].x = most; v[at].y = 1 as $t; }
                            1 => { p[at].y = most; p[at].x = least; q[at].z = most; v[at].y = most; v[at].x = 1 as $t; }
                            2 => { p[at].x = least; p[at].y = 1 as $t; q[at].y = most; v[at].z = most; v[at].x = 3 as $t; }
                            3 => { p[at].x = most - 1 as $t; q[at].x = most - 1 as $t; v[at].w = most; v[at].x = most; v[at].z = 2 as $t; }
                            _ => { p[at].y = most - 1 as $t; q[at].y = most - 3 as $t; v[at].y = most - 2 as $t; }
                        }
                    }
                    let out = one(black_box(&mut p), black_box(&mut q), black_box(&mut v), black_box(&mut d), black_box(&a), black_box(w), k, which);
                    let mut h = 7u64;
                    for v in &p { h = mix(h ^ v.x as u64) ^ v.y as u64; }
                    for v in &q { h = mix(h ^ v.x as u64) ^ mix((v.y as u64).wrapping_add(v.z as u64 >> 3)) ^ v.z as u64; }
                    for v in &v { h = mix(mix(h ^ v.x as u64) ^ v.y as u64) ^ mix(mix(v.z as u64) ^ v.w as u64); }
                    for x in &d { h = mix(h ^ *x as u64); }
                    println!("{turn} {n} {w} {:?} {h:x}", out);
                }
            }
        }
    };
}
loops!(u8s, u8, u64);
loops!(i16s, i16, i64);
loops!(u16s, u16, u64);
loops!(i32s, i32, i64);
loops!(u32s, u32, u64);
loops!(i64s, i64, i64);
loops!(u64s, u64, u64);

macro_rules! floats {
    ($name:ident, $t:ty) => {
        mod $name {
            use super::*;
            #[derive(Clone, Copy)] struct R2 { x: $t, y: $t }
            #[derive(Clone, Copy)] struct R3 { x: $t, y: $t, z: $t }
            #[derive(Clone, Copy)] struct R4 { x: $t, y: $t, z: $t, w: $t }

            #[inline(never)] fn one(p: &mut [R2], q: &mut [R3], r: &mut [R4], d: &mut [$t], k: $t, which: usize) -> [$t; 4] {
                let mut s = [k; 4];
                match which {
                    0 => for v in p.iter_mut() { v.x *= k; v.y *= k; },
                    1 => for (v, u) in p.iter_mut().zip(q.iter()) { *v = R2 { x: v.x * u.x - v.y * u.z, y: v.x * u.z + v.y * u.x }; },
                    2 => for (o, v) in d.iter_mut().zip(p.iter()) { *o = (v.x * v.x + v.y * v.y).sqrt(); },
                    3 => for (o, v) in d.iter_mut().zip(q.iter()) { *o = v.x * v.x + v.y * v.y + v.z * v.z; },
                    4 => for v in r.iter_mut() { v.x += v.z * k; v.y += v.w * k; if v.x < 0.0 || v.x > 100.0 { v.z = -v.z; } if v.y < 0.0 || v.y > 100.0 { v.w = -v.w; } },
                    5 => for v in q.iter_mut() { v.z -= k; if v.z < 0.0 { v.z = -v.z; v.x = -v.x * 0.5; } },
                    6 => for v in p.iter() { s[0] = s[0].min(v.x); s[1] = s[1].min(v.y); s[2] = s[2].max(v.x); s[3] = s[3].max(v.y); },
                    7 => for v in r.iter() { if v.y < s[0] { s[0] = v.y; } if v.y > s[1] { s[1] = v.y; } },
                    8 => for v in p.iter() { let e = (v.x - k) * (v.x - k) + (v.y - k) * (v.y - k); if e < s[0] { s[0] = e; } },
                    9 => for v in r.iter_mut() { v.w = if v.x > v.y { v.x } else { v.z }; },
                    10 => for v in r.iter_mut() { if v.x == v.y { v.w = k; } if v.z != v.z { v.z = 0.0; } },
                    11 => for v in p.iter_mut() { v.x = v.x.max(k); v.y = v.y.min(k); },
                    12 => for v in d.iter() { s[0] = s[0].min(*v); s[1] = s[1].max(*v); },
                    13 => for v in p.iter() { if v.x <= s[0] { s[0] = v.x; s[1] = v.y; } },
                    14 => for v in q.iter() { if v.x >= s[0] { s[0] = v.x; } if v.y > s[0] { s[1] = v.y; } },
                    15 => for v in p.iter_mut() { v.x = -v.x; v.y = v.y.abs(); },
                    16 => for v in r.iter() { s[0] = if s[0] > v.x { s[0] } else { v.x }; s[1] = if v.w < s[1] { v.w } else { s[1] }; },
                    17 => for v in p.iter() { let (a, b) = (v.x < s[0], v.y < s[1]); if a { s[0] = v.x; } if a || b { s[1] = v.y; } },
                    18 => for v in p.iter() { if !(v.x >= s[0]) { s[0] = v.x; } if !(v.y <= s[1]) { s[1] = v.y; } },
                    _ => for v in r.iter_mut() { v.x = v.x / v.y; v.z = v.z - v.x; },
                }
                s
            }

            pub fn run(which: usize, place: usize) {
                let r = |i: u64| mix(i + (which * 64 + place) as u64 * 100_003);
                for turn in 0..160u64 {
                    let n = (r(turn * 7) % if turn % 4 == 0 { 300 } else { 70 }) as usize;
                    let at = |i: u64| { let x = r(turn * 5000 + i); match (turn % 4, x % 40) {
                        (3, 0) => <$t>::NAN, (2 | 3, 1) => <$t>::INFINITY, (2 | 3, 2) => <$t>::NEG_INFINITY,
                        (1..=3, 3..=5) => 0.0, (1..=3, 6..=8) => -0.0,
                        (1, _) => ((x >> 8) % 3) as $t * if x & 128 == 0 { 0.0 } else { 1.0 },
                        _ => ((x >> 8) % 2000) as $t / 8.0 - 60.0 } };
                    let mut nth = 0;
                    let mut next = || { nth += 1; at(nth) };
                    let mut p: Vec<R2> = (0..n).map(|_| R2 { x: next(), y: next() }).collect();
                    let mut q: Vec<R3> = (0..n).map(|_| R3 { x: next(), y: next(), z: next() }).collect();
                    let mut v: Vec<R4> = (0..n).map(|_| R4 { x: next(), y: next(), z: next(), w: next() }).collect();
                    let mut d: Vec<$t> = (0..n).map(|_| next()).collect();
                    let k = [0.5, 0.0, -0.0, 1.0, 1e9, -1e9, <$t>::INFINITY, <$t>::NAN][(r(turn * 7 + 4) % 8) as usize] as $t;
                    let s = one(black_box(&mut p), black_box(&mut q), black_box(&mut v), black_box(&mut d), k, which);
                    // Which NaN it is may differ, and of two zeros `min` and `max` may give either.
                    let is_either = matches!(which, 6 | 11 | 12);
                    let own = |x: $t| if x.is_nan() { 1 } else if is_either && x == 0.0 { 2 } else { x.to_bits() as u64 };
                    let mut h = 7u64;
                    for v in &p { h = mix(mix(h ^ own(v.x)) ^ own(v.y)); }
                    for v in &q { h = mix(mix(mix(h ^ own(v.x)) ^ own(v.y)) ^ own(v.z)); }
                    for v in &v { h = mix(mix(mix(mix(h ^ own(v.x)) ^ own(v.y)) ^ own(v.z)) ^ own(v.w)); }
                    for x in &d { h = mix(h ^ own(*x)); }
                    println!("{turn} {n} {:x?} {h:x}", s.map(own));
                }
            }
        }
    };
}
floats!(f32s, f32);
floats!(f64s, f64);

/// Bytes that are weighed or put together, where sums come close to 2^16 or go past it.
mod bytes {
    use super::*;
    #[derive(Clone, Copy)] struct Pix { r: u8, g: u8, b: u8, a: u8 }

    #[inline(never)] fn one(o: &mut [u8], d: &mut [Pix], s: &[Pix], h: &mut [u16], c: &mut [u32], k: u8, which: usize) {
        match which {
            0 => for (o, p) in o.iter_mut().zip(s) { *o = ((p.r as u32 * 77 + p.g as u32 * 150 + p.b as u32 * 29) >> 8) as u8; },
            1 => for (o, p) in o.iter_mut().zip(s) { *o = ((p.r as u32 * 77 + p.g as u32 * 150 + p.b as u32 * 30) >> 8) as u8; },
            2 => for (o, p) in o.iter_mut().zip(s) { *o = ((p.r as u32 * 77 + p.g as u32 * 150 + p.b as u32 * 29 + 255) >> 8) as u8; },
            3 => for (o, p) in o.iter_mut().zip(s) { *o = ((p.r as u32 * 77 + p.g as u32 * 150 + p.b as u32 * 29 + 256) >> 8) as u8; },
            4 => for (o, p) in o.iter_mut().zip(s) { *o = ((p.r as u32 * 7000 + p.g as u32 * 9000) >> 13) as u8; },
            5 => for (o, p) in o.iter_mut().zip(s) { *o = ((p.r as u16 + p.g as u16 + p.a as u16) >> 2) as u8; },
            6 => for (d, s) in d.iter_mut().zip(s) { let a = s.a as u32; let f = |x: u8, y: u8| ((x as u32 * a + y as u32 * (255 - a) + 128) >> 8) as u8; *d = Pix { r: f(s.r, d.r), g: f(s.g, d.g), b: f(s.b, d.b), a: 255 }; },
            7 => for (d, s) in d.iter_mut().zip(s) { let a = s.a as u32; let f = |x: u8, y: u8| ((x as u32 * a + y as u32 * (255 - a) + 600) >> 8) as u8; *d = Pix { r: f(s.r, d.r), g: f(s.g, d.g), b: f(s.b, d.b), a: d.a }; },
            8 => for (d, s) in d.iter_mut().zip(s) { let a = s.a as u32; let f = |x: u8, y: u8| ((x as u32 * a + y as u32 * (256 - a)) >> 8) as u8; *d = Pix { r: f(s.r, d.r), g: f(s.g, d.g), b: f(s.b, d.b), a: s.a }; },
            9 => for (h, p) in h.iter_mut().zip(s) { *h = p.r as u16 | (p.g as u16) << 8; },
            10 => for (c, p) in c.iter_mut().zip(s) { *c = p.b as u32 | (p.g as u32) << 8 | (p.r as u32) << 16 | 0xff000000; },
            11 => for (c, p) in c.iter_mut().zip(s) { *c = (p.b as u32) << 24 | (p.a as u32) << 8 | 0x12; },
            12 => for (c, p) in c.iter_mut().zip(s) { *c = ((p.b as u32) << 16 | p.a as u32) + p.r as u32; },
            13 => for (h, p) in h.iter_mut().zip(s) { *h = ((p.r as u16 >> 3) << 11) | ((p.g as u16 >> 2) << 5) | (p.b as u16 >> 3); },
            14 => for (c, d) in c.iter().zip(d) { *d = Pix { r: *c as u8, g: (*c >> 8) as u8, b: (*c >> 16) as u8, a: (*c >> 24) as u8 }; },
            15 => for (o, c) in o.iter_mut().zip(c) { *o = (*c >> 24) as u8; },
            16 => for (o, c) in o.iter_mut().zip(c) { *o = (*c >> 9) as u8; },
            17 => for (h, c) in h.iter_mut().zip(c) { *h = (*c >> 16) as u16; },
            18 => for (o, h) in o.iter_mut().zip(h) { *o = (*h >> 8) as u8; },
            19 => for (o, h) in o.iter_mut().zip(h) { *o = (*h as u32 * 257 >> 16) as u8; },
            20 => for p in d { p.r = 255 - p.r; p.g ^= k; p.b = p.b.wrapping_add(k); },
            21 => for (d, s) in d.iter_mut().zip(s) { d.r = d.r.saturating_add(s.r); d.g = d.g.max(s.g); d.b = ((d.b as u16 + s.b as u16 + 1) >> 1) as u8; },
            22 => for (o, p) in o.iter_mut().zip(s) { *o = (p.r as u32 * p.g as u32 * k as u32 >> 16) as u8; },
            // As the first ones, where one more bit is left.
            23 => for (o, p) in o.iter_mut().zip(s) { *o = ((p.r as u32 * 77 + p.g as u32 * 150 + p.b as u32 * 29 + 255) >> 9) as u8; },
            24 => for (o, p) in o.iter_mut().zip(s) { *o = ((p.r as u32 * 77 + p.g as u32 * 150 + p.b as u32 * 29 + 256) >> 9) as u8; },
            25 => for ((o, d), s) in o.iter_mut().zip(d).zip(s) { let a = s.a as u32; *o = ((s.r as u32 * a + d.r as u32 * (255 - a) + 510) >> 9) as u8; },
            26 => for ((o, d), s) in o.iter_mut().zip(d).zip(s) { let a = s.a as u32; *o = ((s.r as u32 * a + d.r as u32 * (255 - a) + 511) >> 9) as u8; },
            27 => for ((o, d), s) in o.iter_mut().zip(d).zip(s) { let a = s.a as u32; *o = ((s.r as u32 * a + d.r as u32 * (257 - a)) >> 9) as u8; },
            28 => for ((o, d), s) in o.iter_mut().zip(d).zip(s) { let a = s.a as u32; *o = ((s.r as u32 * a + d.r as u32 * (258 - a)) >> 9) as u8; },
            _ => for (o, p) in o.iter_mut().zip(s) { *o = ((p.r as u32 * 77 + (p.g as u32) * 178) >> 8) as u8 ^ p.a; },
        }
    }

    pub fn run(which: usize, place: usize) {
        let r = |i: u64| mix(i + (which * 64 + place) as u64 * 100_003);
        for turn in 0..160u64 {
            let n = (r(turn * 7) % if turn % 4 == 0 { 300 } else { 70 }) as usize;
            // Many are the largest or 0.
            let at = |i: u64| { let x = r(turn * 5000 + i); if turn % 2 == 0 { x as u8 } else { [0, 1, 254, 255, 255, 255, 128, 127][(x >> 9) as usize % 8] } };
            let pix = |k: u64| -> Vec<Pix> { (0..n as u64).map(|i| { let i = 4 * i + k * 1200; Pix { r: at(i), g: at(i + 1), b: at(i + 2), a: at(i + 3) } }).collect() };
            let (mut d, s) = (pix(0), pix(1));
            let mut o = vec![7u8; n];
            let mut h: Vec<u16> = (0..n as u64).map(|i| at(i * 2 + 3000) as u16 | (at(i * 2 + 3001) as u16) << 8).collect();
            let mut c: Vec<u32> = (0..n as u64).map(|i| (r(i + 99) as u32) & 0xffffff | (at(i + 4000) as u32) << 24).collect();
            one(&mut o, black_box(&mut d), black_box(&s), &mut h, &mut c, black_box(r(turn) as u8), which);
            let mut all = 7u64;
            for (((o, d), h), c) in o.iter().zip(&d).zip(&h).zip(&c) { all = mix(all ^ (*o as u64 | (*h as u64) << 8 | (*c as u64) << 24)) ^ (d.r as u64 | (d.g as u64) << 8 | (d.b as u64) << 16 | (d.a as u64) << 24); }
            println!("{turn} {n} {all:x}");
        }
    }
}

/// Rows whose fields are of several types, and some with many bytes.
mod mixed {
    use super::*;
    #[derive(Clone, Copy)] struct Token { at: u64, len: u32, line: u16, kind: u8, flags: u8 }
    #[derive(Clone, Copy)] struct Node { a: u64, b: u64, c: u32, d: u32, e: u16, f: u16, g: u8, h: u8, i: i16, j: i32, k: i64, l: [u32; 4] }
    #[derive(Clone, Copy)] struct Small { a: u8, b: u16, c: u8 }

    #[inline(never)] fn one(t: &mut [Token], v: &mut [Node], s: &mut [Small], o: &mut [u32], k: u32, which: usize) -> (u64, usize) {
        let (n, mut all) = (t.len(), 0u64);
        match which {
            0 => for x in t.iter() { all += x.len as u64; },
            1 => for x in t.iter() { all = all.max(x.kind as u64); },
            2 => { let mut m = 0u8; for x in t.iter() { m = m.max(x.kind); } all = m as u64; },
            3 => all = t.iter().filter(|x| x.kind == k as u8).count() as u64,
            4 => for x in t.iter_mut() { x.flags |= x.kind; },
            5 => for x in t.iter_mut() { if x.kind == k as u8 { x.len = x.len.wrapping_add(k); } },
            6 => for i in 0..n { o[i] = t[i].line as u32 + t[i].kind as u32; },
            7 => for x in t.iter_mut() { x.at = x.at.wrapping_add(x.len as u64); x.line = x.line.wrapping_add(1); },
            8 => all = v.iter().filter(|x| x.g == k as u8).count() as u64,
            9 => { let mut m = 0u8; for x in v.iter() { m = m.max(x.h); } all = m as u64; },
            10 => for x in v.iter_mut() { x.g = x.h ^ k as u8; },
            11 => for i in 0..n { o[i] = v[i].e as u32 * v[i].f as u32; },
            12 => for x in v.iter() { all = all.wrapping_add(x.a ^ x.g as u64); },
            13 => for x in v.iter_mut() { x.l = [k; 4]; x.g = 1; },
            14 => for i in 0..n { match v[i].g.checked_add(v[i].h) { Some(z) => v[i].g = z, None => return (all, i) } },
            15 => for i in 0..n { match v[i].i.checked_sub(k as i16) { Some(z) => v[i].i = z, None => return (all, i) } },
            16 => for i in 0..n { o[i] = (v[i].j >> 3) as u32 ^ v[i].i as u32; },
            17 => for x in s.iter_mut() { x.c = x.a; x.b = x.b.wrapping_add(x.a as u16); },
            18 => for x in s.iter() { all = all.wrapping_add(x.b as u64); if x.c > x.a { all += 1; } },
            19 => for i in 0..n { s[i].b = t[i].line; s[i].a = v[i].g; },
            20 => for i in 0..n { o[i] = v[i].l[1].max(v[i].l[3]); v[i].l[0] = o[i]; },
            21 => for i in 0..n { v[i].k = v[i].j as i64 + v[i].i as i64; },
            22 => { let (mut m, mut l) = (0u16, u16::MAX); for x in v.iter() { m = m.max(x.e); l = l.min(x.f); } all = (m as u64) << 16 | l as u64; },
            _ => { let (mut m, mut l) = (i16::MIN, i32::MAX); for x in v.iter() { m = m.max(x.i); l = l.min(x.j); } all = (m as u16 as u64) << 32 | l as u32 as u64; },
        }
        (all, n)
    }

    pub fn run(which: usize, place: usize) {
        for turn in 0..160u64 {
            let mut at = (which * 64 + place) as u64 * 100_003 + turn * 5000;
            let mut raw = || { at += 1; mix(at) };
            let n = (raw() % if turn % 4 == 0 { 300 } else { 70 }) as usize;
            let few = turn % 2 == 0;
            let mut next = || { let x = raw(); if few { x % 5 } else { x } };
            let mut t: Vec<Token> = (0..n).map(|_| Token { at: next(), len: next() as u32, line: next() as u16, kind: next() as u8, flags: next() as u8 }).collect();
            let mut v: Vec<Node> = (0..n).map(|_| Node { a: next(), b: next(), c: next() as u32, d: next() as u32, e: next() as u16, f: next() as u16, g: next() as u8, h: next() as u8, i: next() as i16, j: next() as i32, k: next() as i64, l: [next() as u32, next() as u32, next() as u32, next() as u32] }).collect();
            let mut s: Vec<Small> = (0..n).map(|_| Small { a: next() as u8, b: next() as u16, c: next() as u8 }).collect();
            let mut o = vec![0u32; n];
            if matches!(which, 14 | 15) && few && n > 0 { let at = next() as usize * 13 % n; v[at].g = 255; v[at].h = 1; v[at].i = i16::MIN; }
            let out = one(black_box(&mut t), black_box(&mut v), black_box(&mut s), &mut o, next() as u32 % 5, which);
            let mut h = 7u64;
            for x in &t { h = mix(mix(h ^ x.at) ^ x.len as u64) ^ (x.line as u64 | (x.kind as u64) << 16 | (x.flags as u64) << 24); }
            for x in &v { h = mix(mix(mix(h ^ x.a) ^ x.b) ^ (x.c as u64 | (x.d as u64) << 32)) ^ (x.e as u64 | (x.f as u64) << 16 | (x.g as u64) << 32 | (x.h as u64) << 40 | (x.i as u16 as u64) << 48); h = mix(h ^ x.k as u64) ^ x.j as u32 as u64; for y in x.l { h = mix(h ^ y as u64); } }
            for x in &s { h = mix(h ^ (x.a as u64 | (x.b as u64) << 8 | (x.c as u64) << 24)); }
            for x in &o { h = mix(h ^ *x as u64); }
            println!("{turn} {n} {:?} {h:x}", out);
        }
    }
}

fn main() {
    let case: usize = std::env::args().nth(1).map_or(0, |a| a.parse().unwrap());
    let place = case % PLACES;
    let case = case / PLACES;
    if case < 7 * LOOPS {
        return [u8s::run, i16s::run, u16s::run, i32s::run, u32s::run, i64s::run, u64s::run][case / LOOPS](case % LOOPS, place);
    }
    let case = case - 7 * LOOPS;
    if case < 40 { [f32s::run, f64s::run][case / 20](case % 20, place) } else if case < 70 { bytes::run(case - 40, place) } else { mixed::run(case - 70, place) }
}
