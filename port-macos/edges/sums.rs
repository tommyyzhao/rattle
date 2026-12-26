// Loops around loops that add up whole numbers, where the sums come close to the largest number or go past it. The first
// argument picks a loop, a type and the numbers.
use std::hint::black_box;

fn mix(x: u64) -> u64 { let x = (x ^ x >> 31).wrapping_mul(0x9E37_79B9_7F4A_7C15); let x = (x ^ x >> 29).wrapping_mul(0xBF58_476D_1CE4_E5B9); x ^ x >> 32 }

macro_rules! loops {
    ($name:ident, $t:ty) => {
        mod $name {
            #[inline(never)] pub fn product(o: &mut [$t], a: &[$t], b: &[$t], by: usize, from: $t) { for i in 0..o.len() { let mut s = from; for k in 0..a.len() { s += a[k] * b[k * by + i]; } o[i] = s; } }
            /// Gives the turn that fails. All before it are there to see.
            #[inline(never)] pub fn stops(o: &mut [$t], a: &[$t], b: &[$t], by: usize) -> Option<usize> { for i in 0..o.len() { let mut s: $t = 5; for k in 0..a.len() { let Some(p) = a[k].checked_mul(b[k * by + i]) else { return Some(i) }; let Some(z) = s.checked_add(p) else { return Some(i) }; s = z; } o[i] = s; } None }
            #[inline(never)] pub fn slides(o: &mut [$t], x: &[$t], c: &[$t]) { for i in 0..o.len() { let mut s = 0; for k in 0..c.len() { s += x[i + k] * c[k]; } o[i] = s >> 3; } }
            #[inline(never)] pub fn apart(o: &mut [$t], x: &[$t], q: &[$t], by: usize) { for i in 0..o.len() { let mut s = 0; for k in 0..q.len() { let d = x[k * by + i] - q[k]; s += d * d; } o[i] = s; } }
            #[inline(never)] pub fn bytes(o: &mut [$t], x: &[u8], c: &[$t], by: usize) { for i in 0..o.len() { let mut s = 9; for k in 0..c.len() { s += x[k * by + i] as $t * c[k]; } o[i] = s; } }
            #[inline(never)] pub fn count(o: &mut [$t], x: &[u8], by: usize, l: usize, from: $t) { for i in 0..o.len() { let mut s = from; for k in 0..l { s += x[k * by + i] as $t; } o[i] = s; } }
            #[inline(never)] pub fn takes(o: &mut [$t], a: &[$t], b: &[$t], by: usize) { for i in 0..o.len() { let mut s = o[i]; for k in 0..a.len() { s -= a[k] * b[k * by + i]; } o[i] = s; } }
            #[inline(never)] pub fn adds(o: &mut [$t], a: &[$t], b: &[$t], by: usize) { for i in 0..o.len() { let mut s = o[i]; for k in 0..a.len() { s += b[k * by + i]; } o[i] = s; } }
            #[inline(never)] pub fn two(o: &mut [$t], p: &mut [$t], a: &[$t], b: &[$t], by: usize) { for i in 0..o.len() { let (mut s, mut t) = (1, 2); for k in 0..a.len() { let x = b[k * by + i]; s += x * a[k]; t += x; } o[i] = s; p[i] = t; } }
            #[inline(never)] pub fn scaled(o: &mut [$t], b: &[$t], by: usize, l: usize, scale: $t, more: $t) { for i in 0..o.len() { let mut s = 0; for k in 0..l { s += b[k * by + i] * scale; } o[i] = s + more; } }
            #[inline(never)] pub fn squares(o: &mut [$t], b: &[$t], by: usize, l: usize) { for i in 0..o.len() { let mut s = 0; for k in 0..l { let x = b[k * by + i]; s += x * x; } o[i] = s; } }
            #[inline(never)] pub fn numbers(o: &mut [$t], b: &[$t], by: usize, l: usize) { for i in 0..o.len() { let mut s = 0; for k in 0..l { s += b[k * by + i] * i as $t; } o[i] = s; } }
            #[inline(never)] pub fn unrolled(o: &mut [$t], b: &[$t], by: usize, l: usize) { for i in 0..o.len() { let mut s = 3; for k in 0..l { s += b[2 * k * by + i]; s += b[(2 * k + 1) * by + i]; } o[i] = s; } }
            #[inline(never)] pub fn least(o: &mut [$t], b: &[$t], by: usize, l: usize) { for i in 0..o.len() { let mut s = 0; for k in 0..l { let x = b[k * by + i]; s = s * 2 + x; } o[i] = s; } }
            #[inline(never)] pub fn zipped(o: &mut [$t], a: &[$t], x: &[$t]) { for (i, o) in o.iter_mut().enumerate() { *o = x.iter().zip(&a[i..]).map(|(x, y)| x * y).fold(0, |s, x| s + x); } }
            #[inline(never)] pub fn lists(o: &mut [$t], a: &[$t], b: &[Vec<$t>]) { for i in 0..o.len() { let mut s = 0; for k in 0..a.len() { s += a[k] * b[k][i]; } o[i] = s; } }
            #[inline(never)] pub fn square(o: &mut [$t], x: &[$t], k: &[$t], w: usize, r: usize) { for i in 0..o.len() { let mut s = 4; for y in 0..r { for x_ in 0..r { s += x[y * w + i + x_] * k[y * r + x_]; } } o[i] = s; } }
            #[inline(never)] pub fn both(o: &mut [$t], x: &[$t], c: &[$t]) { for (o, w) in o.iter_mut().zip(x.windows(c.len().max(1))) { *o = w.iter().zip(c).fold(0, |s, (x, y)| s + x * y); } }
            #[inline(never)] pub fn rows(o: &mut [$t], x: &[Vec<$t>], c: &[$t]) { for i in 0..o.len() { let mut s = 0; for (r, c) in x.iter().zip(c) { s += r[i] * c; } o[i] = s; } }
            #[inline(never)] pub fn joined(o: &mut [$t], a: &[$t], b: &[$t], by: usize, l: usize) { for i in 0..o.len() { let mut s = 1; for k in 0..l { s += a[k]; } for k in 0..l { s += b[k * by + i]; } o[i] = s; } }
        }
    };
}
loops!(i32s, i32);
loops!(u32s, u32);
loops!(i64s, i64);
#[inline(never)] fn long(o: &mut [i64], a: &[i32], b: &[i32], by: usize) { for i in 0..o.len() { let mut s = 0; for k in 0..a.len() { s += a[k] as i64 * b[k * by + i] as i64; } o[i] = s; } }
#[inline(never)] fn longer(o: &mut [i64], a: &[i32], b: &[i32], by: usize, from: i64) { for i in 0..o.len() { let mut s = from; for k in 0..a.len() { let d = b[k * by + i] - a[k]; s += d as i64; } o[i] = s; } }
#[inline(never)] fn halves(o: &mut [i32], x: &[i16], c: &[i16], by: usize) { for i in 0..o.len() { let mut s = 0; for k in 0..c.len() { s += x[k * by + i] as i32 * c[k] as i32; } o[i] = s; } }

fn main() {
    let case: u64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let r = |k: u64| mix(case / 23 * 1000 + k);
    let n = [0, 1, 4, 7, 8, 9, 10, 16, 17, 31, 33, 40, 64, 65, 70, 5000][(r(1) % 16) as usize];
    let l = [0, 1, 2, 3, 5, 8, 13][(r(2) % 7) as usize];
    let by = n + (r(3) % 4) as usize * 5;
    // How close the sums come to the largest number.
    let near = [0.01, 0.3, 0.9, 1.0, 1.1, 2.0][(r(4) % 6) as usize];
    macro_rules! run {
        ($m:ident, $t:ty) => {{
            let top = <$t>::MAX as f64;
            // Numbers that are at most this, or in one list of four just this. Most have both signs, and one in four a number
            // at the very end.
            let some = |len: usize, most: f64, k: u64| -> Vec<$t> {
                let is_up = <$t>::MIN == 0 || r(5) % 3 == 0;
                let is_even = r(5) % 4 == 0;
                let mut all: Vec<$t> = (0..len as u64).map(|i| { let x = if is_even { 1.0 } else { (mix(i ^ k << 32 ^ case) % 4096) as f64 / 4096.0 }; ((if is_up { x } else { x * 2.0 - 1.0 }) * most) as $t }).collect();
                if len > 0 && r(k + 50) % 4 == 0 { all[r(k + 51) as usize % len] = [<$t>::MIN, <$t>::MAX, <$t>::MAX / 2][(r(k + 52) % 3) as usize]; }
                all
            };
            let told = |o: &[$t]| println!("{} {:?}", o.iter().fold(0u64, |h, &x| mix(h ^ x as u64)), &o[..o.len().min(4)]);
            // Of `l` products, and of `l` numbers.
            let (each, one) = ((top * near / l.max(1) as f64).sqrt() * 1.4, top * near / l.max(1) as f64);
            let bytes: Vec<u8> = (0..by * l + n).map(|i| mix(i as u64 ^ case) as u8).collect();
            let mut o = vec![0 as $t; n];
            match case % 23 {
                0 => { $m::product(&mut o, &some(l, each, 10), &some(by * l, each, 11), by, black_box(7)); told(&o) }
                1 => { println!("{:?}", $m::stops(&mut o, &some(l, each, 10), &some(by * l, each, 11), by)); told(&o) }
                2 => { $m::slides(&mut o, &some(n + l, each, 12), &some(l, each, 13)); told(&o) }
                3 => { $m::apart(&mut o, &some(by * l, each * 0.6, 14), &some(l, each * 0.6, 15), by); told(&o) }
                4 => { $m::bytes(&mut o, &bytes, &some(l, one / 200.0, 16), by); told(&o) }
                5 => { $m::count(&mut o, &bytes, by, l, <$t>::MAX - black_box((r(17) % 3000) as $t)); told(&o) }
                6 => { let mut o = some(n, top * 0.3, 18); $m::takes(&mut o, &some(l, each * 0.7, 19), &some(by * l, each * 0.7, 20), by); told(&o) }
                7 => { let mut o = some(n, top * 0.3, 18); $m::adds(&mut o, &some(l, each, 19), &some(by * l, one, 20), by); told(&o) }
                8 => { let mut p = vec![0 as $t; n]; $m::two(&mut o, &mut p, &some(l, each, 21), &some(by * l, each, 22), by); told(&o); told(&p) }
                9 => { let v = some(2, top.sqrt(), 23); $m::scaled(&mut o, &some(by * l, one / top.sqrt(), 24), by, l, v[0], v[1]); told(&o) }
                10 => { $m::squares(&mut o, &some(by * l, each, 25), by, l); told(&o) }
                11 => { $m::numbers(&mut o, &some(by * l, one / n.max(1) as f64, 26), by, l); told(&o) }
                12 => { $m::unrolled(&mut o, &some(by * l * 2, one * 0.5, 27), by, l); told(&o) }
                13 => { $m::least(&mut o, &some(by * l, top * near / (1u64 << l) as f64, 28), by, l); told(&o) }
                14 => { $m::zipped(&mut o, &some(n + l, each, 29), &some(l, each, 30)); told(&o) }
                15 => { let b: Vec<Vec<$t>> = (0..l as u64).map(|k| some(n, each, 31 + k)).collect(); $m::lists(&mut o, &some(l, each, 30), &b); told(&o) }
                19 => { let r = (l as f64).sqrt() as usize; $m::square(&mut o, &some(by * r + r, each, 32), &some(r * r, each, 33), by, r); told(&o) }
                20 => { $m::both(&mut o, &some(n + l, each, 34), &some(l, each, 35)); told(&o) }
                21 => { let b: Vec<Vec<$t>> = (0..l as u64).map(|k| some(n + (r(60 + k) % 40 / 39) as usize, each, 31 + k)).collect(); $m::rows(&mut o, &b, &some(l, each, 30)); told(&o) }
                22 => { $m::joined(&mut o, &some(l, one * 0.5, 36), &some(by * l, one * 0.5, 37), by, l); told(&o) }
                k => {
                    let of = |x: Vec<$t>| -> Vec<i32> { x.iter().map(|&x| x as i32 >> [0, 1, 8][(r(6) % 3) as usize]).collect() };
                    let (a, b) = (of(some(l, top, 40)), of(some(by * l, top, 41)));
                    let mut o = vec![0i64; n];
                    if k == 16 { long(&mut o, &a, &b, by); println!("{:?}", o.iter().fold(0u64, |h, &x| mix(h ^ x as u64))) }
                    if k == 17 { longer(&mut o, &a, &b, by, i64::MAX - (r(42) % 4) as i64 * (1 << 31)); println!("{:?}", o.iter().fold(0u64, |h, &x| mix(h ^ x as u64))) }
                    if k == 18 { let h = |x: &[i32]| -> Vec<i16> { x.iter().map(|&x| (x >> 16) as i16).collect() }; let mut o = vec![0i32; n]; halves(&mut o, &h(&b), &h(&a), by); println!("{:?}", o.iter().fold(0u64, |h, &x| mix(h ^ x as u64))) }
                }
            }
        }};
    }
    match black_box(r(0) % 3) { 0 => run!(i32s, i32), 1 => run!(u32s, u32), _ => run!(i64s, i64) }
}
