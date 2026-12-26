// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! Loops that find where the least or greatest number is, the first or the last of equals, in arrays where new ones are
//! rare, or come at each turn, or are all the same; and the least and greatest themselves over some pages.

use std::hint::black_box;

fn mix(mut x: u64) -> u64 {
    x = x.wrapping_add(0x9e3779b97f4a7c15);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

macro_rules! finds {
    ($t:ty, $a:expr, $start:expr, $($op:tt)+) => {{
        #[inline(never)] fn first(a: &[$t], start: $t) -> ($t, usize) { let (mut m, mut at) = (start, 77777); for (i, &x) in a.iter().enumerate() { if x $($op)+ m { m = x; at = i; } } (m, at) }
        #[inline(never)] fn place(a: &[$t]) -> usize { let mut at = 0; for i in 1..a.len() { if a[i] $($op)+ a[at] { at = i; } } at }
        #[inline(never)] fn back(a: &[$t], start: $t) -> ($t, usize) { let (mut m, mut at) = (start, 0); let mut i = a.len(); while i > 0 { i -= 1; if a[i] $($op)+ m { m = a[i]; at = i; } } (m, at) }
        #[inline(never)] fn count(a: &[$t], start: $t) -> ($t, u32, usize) { let (mut m, mut n, mut at) = (start, 0u32, 0); for (i, &x) in a.iter().enumerate() { if x $($op)+ m { m = x; n += 1; at = i; } } (m, n, at) }
        let a = $a;
        println!("{:?} {} {:?} {:?}", first(a, $start), place(a), back(a, $start), count(a, $start));
        // One by one, for this program's own sake.
        let (mut m, mut at) = (black_box($start), 77777);
        for i in 0..a.len() { let x = black_box(a[i]); if x $($op)+ m { m = x; at = i; } }
        assert!(format!("{:?}", (m, at)) == format!("{:?}", first(a, $start)));
    }};
}

fn main() {
    let case: u64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let r = |k: u64| mix(case * 1000 + k);
    let len = [0, 1, 30, 100, 1000, 4097, 9000, 20000][(r(1) % 8) as usize] + (r(2) % 40) as usize;
    let few = [2, 5, 1000, 1 << 20, u64::MAX][(r(3) % 5) as usize];
    let l: Vec<i64> = (0..len as u64).map(|i| {
        let x = mix(i ^ case * 77) % few;
        (match case % 6 { 0 | 1 => x, 2 => i, 3 => 3u64.wrapping_sub(i), 4 => 5, _ => if i % 64 == 9 { i } else { x % 9 } }).wrapping_sub(if case % 4 < 2 { few / 2 } else { 0 }) as i64
    }).collect();
    let skip = (r(4) as usize % 5).min(len);
    let w: Vec<i32> = l.iter().map(|&x| x as i32).collect();
    let u: Vec<u32> = l.iter().map(|&x| x as u32).collect();
    let b: Vec<u8> = l.iter().map(|&x| x as u8).collect();
    let d: Vec<f64> = l.iter().map(|&x| if x % 11 == 7 { f64::NAN } else { x as f64 / 7.0 }).collect();
    let s: Vec<f32> = d.iter().map(|&x| if x == 0.0 && case % 2 == 0 { -0.0 } else { x as f32 }).collect();
    let (l, w, u, b, d, s) = (&l[skip..], &w[skip..], &u[skip..], &b[skip..], &d[skip..], &s[skip..]);
    if w.len() > 0 {
        finds!(i32, w, i32::MIN, >);
        finds!(i32, w, i32::MIN, >=);
        finds!(i32, w, i32::MAX, <);
        finds!(i32, w, 100, <=);
        finds!(u32, u, 0, >);
        finds!(u32, u, u32::MAX, <);
        finds!(i64, l, i64::MIN, >);
        finds!(i64, l, 3, <);
        finds!(u8, b, 0, >);
        finds!(u8, b, 255, <=);
        finds!(f64, d, f64::NEG_INFINITY, >);
        finds!(f64, d, f64::INFINITY, <);
        finds!(f32, s, 0.0, >=);
        finds!(f32, s, f32::INFINITY, <);
    }
    // Bits, as a zero has a sign.
    let bits = |x: f32| x.to_bits();
    #[inline(never)] fn low(a: &[f32], m: f32) -> f32 { let mut m = m; for &x in a { if x < m { m = x; } } m }
    #[inline(never)] fn high(a: &[f32], m: f32) -> f32 { let mut m = m; for &x in a { if x > m { m = x; } } m }
    #[inline(never)] fn high_last(a: &[f32], m: f32) -> f32 { let mut m = m; for &x in a { if x >= m { m = x; } } m }
    #[inline(never)] fn low64(a: &[f64], m: f64) -> (f64, f64) { let (mut m, mut before) = (m, 0.5); for &x in a { if x < m { before = m; m = x; } } (m, before) }
    println!("{:x} {:x} {:x} {:?}", bits(low(s, 9.0)), bits(high(s, -9.0)), bits(high_last(s, -0.0)), low64(d, 1e9));
}
