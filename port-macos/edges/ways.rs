// Loops whose turns may go more than one way, by what no turn changes or by what they load: with loops inside that all
// turns skip or none does, and with what only one way computes, where the first turns may go the other. The first argument
// picks a type, then a loop, then the numbers.
use std::hint::black_box;

fn mix(mut x: u64) -> u64 {
    x = x.wrapping_add(0x9e3779b97f4a7c15);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

#[inline(never)]
fn other(i: usize) -> usize {
    black_box(i) & 5
}

#[inline(never)]
fn nothing(i: usize) -> usize {
    black_box(i) * 0
}

const LOOPS: usize = 43;
const PLACES: usize = 8;

macro_rules! loops {
    ($name:ident, $t:ty) => {
        mod $name {
            use super::*;

            /// The sign bit, or the one below it.
            const HIGH: $t = <$t>::MAX / 2 + 1;

            #[inline(never)] fn one(o: &mut [$t], a: &[$t], c: &[$t], p: &mut [[$t; 2]], k: $t, m: $t, n: usize, which: usize) -> $t {
                let mut s = 0 as $t;
                match which {
                    0 => for i in 0..o.len() { let mut x = a[i] + 1; for t in 0..c.len() { x ^= c[t].wrapping_mul(i as $t); } o[i] = x; },
                    1 => for i in 0..o.len() { let mut x = a[i] + 1; let mut j = n; while j > 0 { x = x / 3 + j as $t; j >>= 1; } o[i] = x; },
                    2 => for i in 0..p.len() { let mut x = p[i][1]; for t in 0..c.len() { x = x.wrapping_add(a[i] ^ c[t]); } p[i][0] = x; },
                    3 => for i in 0..o.len() { let x = a[i]; if x > k { let mut y = x; for t in c { y ^= *t; } o[i] = y; } else if m != 0 { o[i] = x + k / m; } else { o[i] = 1; } },
                    4 => for i in 0..o.len() { let x = a[i]; if x == k { let mut y = x; for t in c { y = y.wrapping_mul(3) ^ *t; } o[i] = y; } else { o[i] = x + 2; if n > 2 { o[i] = x + 1; } } },
                    5 => for x in a { let mut y = *x; for t in c { y ^= *t; } s = s.wrapping_add(y); },
                    6 => for x in a { let mut y = *x + 1; for t in c { y = y.wrapping_mul(5) ^ *t; } s = s.max(y); },
                    7 => for i in 0..o.len() { if n > 0 { o[i] = a[i] + 1; } else { o[i] = a[i] + 2; } },
                    8 => for i in 0..o.len() { let mut x = a[i] + 1; if n > 1 { for t in 0..n { x ^= t as $t; } } else if n == 1 { x = x + 3; } o[i] = x; },
                    9 => for i in 0..o.len() { let mut x = a[i] + 1; for t in 0..n { for q in 0..c.len() { x ^= c[q].wrapping_add(t as $t); } } o[i] = x; },
                    10 => for i in 0..o.len() { if i < n { let mut y = 1 as $t; for t in c { y ^= *t; } o[i] = y; } else { o[i] = a[i] + k; } },
                    11 => for i in 0..o.len() { let x = a[i]; if x > k { let mut y = x; for t in c { y ^= *t; } s = s.wrapping_add(y); } else { s = s.wrapping_add(x + if m != 0 { k / m } else { 7 }); } o[i] = s; },
                    12 => for i in 0..o.len() { let x = a[i]; if x > k { for t in c { s ^= *t; } } else { s = s.wrapping_add(x); } },
                    13 => for i in 0..o.len() { let x = a[i] + 1; if n > 3 && c.len() > n { return x; } o[i] = x; },
                    14 => for i in 0..o.len() { let x = a[i]; if x > k { let mut y = x; for t in c { y ^= *t; } o[i] = y; } else { if m == 0 { return x; } o[i] = x + k / m; } },
                    15 => for v in p.iter_mut() { if v[0] > k { for t in c { v[1] ^= *t; } } else { v[1] = v[0].wrapping_add(k); } },
                    16 => for v in p.iter_mut() { let mut y = v[0]; for t in c { y = y.wrapping_mul(7) ^ *t; } v[0] = v[1]; v[1] = y; },
                    17 => for i in 0..o.len() { let x = a[i]; if x > k { let mut y = x; for t in c { y ^= *t; } o[i] = y; } else { o[i] = c.get(n).copied().unwrap_or(9).wrapping_add(x); } },
                    18 => for i in 0..o.len() { let mut x = a[i]; let mut j = 0; while j < c.len() && c[j] != k { x = x.wrapping_add(c[j]); j += 1; } o[i] = x; },
                    19 => for i in 0..o.len() { let x; if a[i] > k { o[i] = a[i] + 1; x = m; } else { o[i] = 2; x = n as $t; } if x == 3 { break; } },
                    20 => for i in 0..a.len() { let x; if a[i] > k { s = s.wrapping_add(a[i]); x = m; } else { s = s.wrapping_add(1); x = n as $t; } if x == 3 { break; } },
                    21 => for i in 0..o.len() { let x; if a[i] > k { o[i] = a[i] + 1; x = i; } else { o[i] = 2; x = 0; } if x >= n * 4 { break; } },
                    22 => for i in 0..a.len() { let x; if a[i] > k { s = s.wrapping_add(a[i]); x = i; } else { s = s.wrapping_add(1); x = 0; } if x >= n * 4 { break; } },
                    23 => for i in 0..a.len() { let mut x = i; if a[i] == k { x = nothing(i); } s = s.wrapping_add(if a[i] > k { a[i] } else { 1 }); if x >= n * 4 { break; } },
                    24 => for i in 0..a.len() { let mut x = i; if a[i] == k { x = nothing(i); } if p[i][1] > k { s = s.wrapping_add(a[i]); } else { s = s.wrapping_sub(p[i][1]); } if x >= n * 4 { break; } },
                    25 => for i in 0..o.len() { let mut x = i; if a[i] == k { x = nothing(i); } o[i] = a[i] + 1; if x >= n * 4 { break; } },
                    26 => for i in 0..o.len() { let x; if a[i] > k { s = s.wrapping_add(a[i]); x = m; } else { s = s.wrapping_add(1); x = n as $t; } o[i] = x.wrapping_mul(3) ^ 5; },
                    27 => for i in 0..o.len() { let x; if a[i] > k { o[i] = a[i]; x = m; } else { o[i] = 1; x = n as $t; } p[i][0] = x.wrapping_mul(3) ^ 5; },
                    28 => for i in 0..o.len() { let x; if a[i] > k { p[i][0] = a[i]; x = i; } else { p[i][0] = 1; x = i + n; } if x >= n * 6 { break; } o[i] = 3; },
                    29 => for i in 0..a.len() { if i < n { s = other(s as usize) as $t; } s = s.wrapping_add(a[i]); },
                    30 => for i in 0..o.len() { if i < n * 3 { s = other(i) as $t; } o[i] = a[i] + 1; },
                    31 => for i in 0..o.len() { if m == 0 && i < n * 3 { s = other(i) as $t; } o[i] = a[i] + 1; },
                    32 => { let mut v = Vec::new(); for i in 0..a.len() { if i >= n * 4 { s = other(i) as $t; } v.push(a[i] ^ 3); } for x in &v { s = s.wrapping_mul(3).wrapping_add(*x); } },
                    33 => for i in 0..o.len() { let x = a[i].wrapping_mul(HIGH + 37); o[i] = if x > HIGH + 1 { x ^ 9 } else { x.wrapping_add(1) }; },
                    34 => for i in 0..o.len() { let x = a[i].wrapping_mul(HIGH + 37); o[i] = if x > k.wrapping_mul(HIGH + 21) { x ^ 9 } else { x.wrapping_add(1) }; },
                    35 => for i in 0..o.len() { let x = a[i].wrapping_mul(37); o[i] = x ^ ((x.wrapping_sub(97) < 26) as $t) << 5; },
                    36 => for i in 0..o.len() { let x = a[i].wrapping_mul(HIGH + 37); o[i] = if HIGH + 5 > x { x } else { 3 }; p[i][0] = if x > HIGH + 5 { HIGH + 5 } else { 1 }; },
                    37 => for i in 0..o.len() { let x = a[i].wrapping_mul(HIGH + 37); o[i] = if x > HIGH + 5 { x ^ 9 } else { x.wrapping_add(k) }; },
                    38 => for i in 0..a.len() { s = s.wrapping_add((a[i].wrapping_mul(HIGH + 37) > HIGH + 19) as $t); },
                    39 => for i in 0..o.len() { let x = a[i] ^ k; o[i] = k; if x >= m { o[i] = x - m; } },
                    40 => for i in 0..o.len() { let x = a[i]; o[i] = k; if x > k { o[i] = x - k; s = s.wrapping_add(1); } },
                    41 => for i in 0..o.len() { let x = a[i]; o[i] = k; if x > k { s = s.wrapping_add(1); } else { o[i] = m; s = s.wrapping_add(3); } p[i][1] = a[i]; },
                    _ => for x in a { let mut y = *x; for t in c { y = y.wrapping_sub(*t); } if y > k { s = s.wrapping_add(1); } },
                }
                s
            }

            pub fn run(which: usize, place: usize) {
                let r = |i: u64| mix(i + (which * 64 + place) as u64 * 100_003);
                for turn in 0..200u64 {
                    let len = (r(turn * 9) % if turn % 4 == 0 { 300 } else { 90 }) as usize;
                    let few = |k: u64, most: u64| if r(turn * 9 + k) % 2 == 0 { 0 } else { r(turn * 9 + k) / 2 % most };
                    let k = (r(turn * 9 + 1) % 6) as $t;
                    // The first turns, or all, may go another way than most.
                    let first = [0, 1, 2, 7, 8, 9, 16, 40, len][(r(turn * 9 + 2) % 9) as usize];
                    let others = r(turn * 9 + 3) % 3;
                    let at = |i: usize| (match others { 0 => r(turn * 1000 + i as u64) % 9, 1 => r(turn * 1000 + i as u64) % (k as u64 + 1), _ => k as u64 + 1 }) as $t;
                    let a: Vec<$t> = (0..len).map(|i| if i < first { k + (r(turn * 1000 + i as u64 + 500) % 2) as $t } else { at(i) }).collect();
                    let c: Vec<$t> = (0..few(4, 9)).map(|i| (r(turn * 1000 + i + 700) % 8) as $t).collect();
                    let mut p: Vec<[$t; 2]> = (0..len).map(|i| [a[i], at(i + 1000)]).collect();
                    let mut o: Vec<$t> = (0..len).map(|i| (i % 7) as $t).collect();
                    let (m, n) = (few(5, 4) as $t, few(6, 12) as usize);
                    let s = one(black_box(&mut o), black_box(&a), black_box(&c), black_box(&mut p), k, black_box(m), black_box(n), which);
                    let all = o.iter().chain(p.iter().flatten()).fold(7u64, |h, x| mix(h ^ *x as u64));
                    println!("{turn} {len} {k} {m} {n} {} {s} {all:x}", c.len());
                }
            }
        }
    };
}
loops!(u8s, u8);
loops!(i32s, i32);
loops!(u32s, u32);
loops!(i64s, i64);

fn main() {
    let case: usize = std::env::args().nth(1).map_or(0, |a| a.parse().unwrap());
    [u8s::run, i32s::run, u32s::run, i64s::run][case / PLACES / LOOPS](case / PLACES % LOOPS, case % PLACES);
}
