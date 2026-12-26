// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! Casts between floats and integers, limits, and the least and greatest of floats, one by one and on lanes: with NaNs of
//! both kinds, zeros of both signs, infinities, and numbers next to what each integer can have.

use std::hint::black_box;

fn mix(mut x: u64) -> u64 {
    x = x.wrapping_add(0x9e3779b97f4a7c15);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

const BOUNDS: [f64; 15] = [0.0, 1.0, 127.0, 128.0, 255.0, 256.0, 32767.0, 32768.0, 65535.0, 65536.0, 2147483647.0, 2147483648.0, 4294967295.0, 9223372036854775807.0, 18446744073709551615.0];

fn double(r: u64) -> f64 {
    let x = mix(r);
    let sign = if x & 1 == 0 { 1.0 } else { -1.0 };
    match x >> 1 & 15 {
        0 => f64::from_bits(mix(x)),
        1 => f64::from_bits(0x7ff0_0000_0000_0001 | mix(x)), // a NaN, often a signaling one
        2 => sign * 0.0,
        3 => sign * f64::INFINITY,
        4..=8 => sign * (BOUNDS[(x >> 8) as usize % 15] + (x >> 16 & 7) as f64 * 0.25 - 0.75),
        9 => sign * f64::from_bits(BOUNDS[(x >> 8) as usize % 15].to_bits() + (x >> 16 & 1)),
        10 => sign * f64::from_bits(BOUNDS[1 + (x >> 8) as usize % 14].to_bits() - 1),
        _ => sign * (x >> 40) as f64 / 1000.0,
    }
}

fn single(r: u64) -> f32 {
    let x = mix(r ^ 0x1234);
    if x % 13 == 0 { f32::from_bits(0x7f80_0001 | x as u32) } else { double(r) as f32 }
}

fn long(r: u64) -> i64 {
    let x = mix(r);
    match x % 5 {
        0 => x as i64 >> (x >> 8 & 63),
        1 => (1i64 << (x >> 8 & 63)).wrapping_add((x >> 16 & 3) as i64 - 1),
        2 => (1i64 << (x >> 8 & 63)).wrapping_neg().wrapping_add((x >> 16 & 3) as i64 - 1),
        3 => (x >> 8 & 1023) as i64 - 512,
        _ => x as i64,
    }
}

// Said in full, which neither compiler may read otherwise.
fn least<T: PartialOrd + Copy>(a: T, b: T) -> T { if (a < b) | (b != b) { a } else { b } }
fn greatest<T: PartialOrd + Copy>(a: T, b: T) -> T { if (a > b) | (b != b) { a } else { b } }

// On lanes, then one by one.
macro_rules! each {
    ($a:expr, $from:ty, $to:ty, |$x:ident| $e:expr, $bits:expr) => {{
        #[inline(never)] fn lanes(o: &mut [$to], a: &[$from]) { for (o, &$x) in o.iter_mut().zip(a) { *o = $e; } }
        #[inline(never)] fn one($x: $from) -> $to { $e }
        let a = $a;
        let mut o = vec![<$to>::default(); a.len()];
        lanes(&mut o, a);
        let bits = $bits;
        let mut h = 0u64;
        for (&x, &y) in a.iter().zip(&o) {
            let z = one(black_box(x));
            if bits(y) != bits(z) { println!("line {}: {:?} gives {:?} on lanes, and {:?}", line!(), x, y, z); }
            h = mix(h ^ bits(y));
        }
        println!("{} {:x}", line!(), h);
    }};
}
macro_rules! fold {
    ($a:expr, $t:ty, $start:expr, |$m:ident, $x:ident| $e:expr) => {{
        #[inline(never)] fn all(a: &[$t], start: $t) -> $t { let mut $m = start; for &$x in a { $m = $e; } $m }
        #[inline(never)] fn next($m: $t, $x: $t) -> $t { $e }
        let a = $a;
        let mut m = black_box($start);
        for &x in a { m = next(m, black_box(x)); }
        let all = all(a, $start);
        if all.to_bits() != m.to_bits() { println!("line {}: {:?} {:x}, and one by one {:?} {:x}", line!(), all, all.to_bits(), m, m.to_bits()); }
        println!("{} {:x}", line!(), m.to_bits());
    }};
}

fn main() {
    let case: u64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let len = (mix(case) % 9 * 13 + mix(case + 1) % 40) as usize;
    let r = |k: u64, i: usize| mix(case * 64 + k) ^ mix(i as u64);
    let d: Vec<f64> = (0..len).map(|i| double(r(0, i))).collect();
    let s: Vec<f32> = (0..len).map(|i| single(r(1, i))).collect();
    let l: Vec<i64> = (0..len).map(|i| long(r(2, i))).collect();
    let (d, s, l) = (&d[..], &s[..], &l[..]);
    let ul: Vec<u64> = l.iter().map(|&x| x as u64).collect();
    let w: Vec<i32> = l.iter().map(|&x| x as i32).collect();
    let uw: Vec<u32> = l.iter().map(|&x| x as u32).collect();
    let h: Vec<i16> = l.iter().map(|&x| x as i16).collect();
    let b: Vec<u8> = l.iter().map(|&x| x as u8).collect();
    let (f, g) = (|x: f32| x.to_bits() as u64, |x: f64| x.to_bits());
    each!(d, f64, u64, |x| x as u64, |x| x);
    each!(d, f64, i64, |x| x as i64, |x| x as u64);
    each!(d, f64, u32, |x| x as u32, |x| x as u64);
    each!(d, f64, i32, |x| x as i32, |x| x as u64);
    each!(d, f64, u8, |x| x as u8, |x| x as u64);
    each!(d, f64, i16, |x| x as i16, |x| x as u64);
    each!(s, f32, u64, |x| x as u64, |x| x);
    each!(s, f32, i64, |x| x as i64, |x| x as u64);
    each!(s, f32, u32, |x| x as u32, |x| x as u64);
    each!(s, f32, i32, |x| x as i32, |x| x as u64);
    each!(s, f32, u16, |x| x as u16, |x| x as u64);
    each!(s, f32, i16, |x| x as i16, |x| x as u64);
    each!(s, f32, u8, |x| x as u8, |x| x as u64);
    each!(s, f32, i8, |x| x as i8, |x| x as u64);
    each!(l, i64, f64, |x| x as f64, g);
    each!(l, i64, f32, |x| x as f32, f);
    each!(&ul[..], u64, f64, |x| x as f64, g);
    each!(&ul[..], u64, f32, |x| x as f32, f);
    each!(&w[..], i32, f64, |x| x as f64, g);
    each!(&w[..], i32, f32, |x| x as f32, f);
    each!(&uw[..], u32, f64, |x| x as f64, g);
    each!(&uw[..], u32, f32, |x| x as f32, f);
    each!(&h[..], i16, f32, |x| x as f32 * 0.5, f);
    each!(&b[..], u8, f32, |x| x as f32 / 255.0, f);
    each!(&b[..], u8, f64, |x| x as f64 / 255.0, g);
    each!(s, f32, u8, |x| (least(greatest(x, 0.0), 1.0) * 255.0 + 0.5) as u8, |x| x as u64);
    each!(s, f32, f32, |x| least(greatest(x, -1.0), 1.0), f);
    each!(s, f32, f32, |x| greatest(x, 0.0), f);
    each!(s, f32, f32, |x| least(-0.0, x), f);
    each!(d, f64, f64, |x| greatest(least(x, 255.0), -0.0), g);
    // Integers held to a range and made narrower.
    each!(&w[..], i32, u8, |x| x.clamp(0, 255) as u8, |x| x as u64);
    each!(&w[..], i32, u8, |x| x.clamp(1, 254) as u8, |x| x as u64);
    each!(&w[..], i32, i8, |x| x.clamp(-128, 127) as i8, |x| x as u64);
    each!(&w[..], i32, i8, |x| x.clamp(-100, 127) as i8, |x| x as u64);
    each!(&w[..], i32, i16, |x| x.clamp(-32768, 32767) as i16, |x| x as u64);
    each!(&w[..], i32, i16, |x| x.clamp(-5, 40000) as i16, |x| x as u64);
    each!(&w[..], i32, u16, |x| x.clamp(0, 65535) as u16, |x| x as u64);
    each!(&w[..], i32, u16, |x| x.clamp(3, 65535) as u16, |x| x as u64);
    each!(&h[..], i16, u8, |x| x.clamp(0, 255) as u8, |x| x as u64);
    each!(&h[..], i16, u8, |x| x.clamp(-1, 255) as u8, |x| x as u64);
    each!(&h[..], i16, i8, |x| x.clamp(-128, 127) as i8, |x| x as u64);
    each!(l, i64, i32, |x| x.clamp(-2147483648, 2147483647) as i32, |x| x as u64);
    each!(l, i64, u8, |x| x.clamp(0, 255) as u8, |x| x as u64);
    // Of numbers of one sign, of some that are 0, and of any.
    for (k, start) in [0.0, -0.0, f64::INFINITY, f64::NEG_INFINITY, f64::NAN, 7.5].into_iter().enumerate() {
        let e: Vec<f64> = d.iter().enumerate().map(|(i, &x)| match (case as usize + k) % 4 { 0 => x, 1 => x.abs(), 2 => -x.abs(), _ => if i % 7 == 3 { x * 0.0 } else { x.abs() } }).collect();
        let t: Vec<f32> = e.iter().zip(s).map(|(&x, &y)| if x != x { y } else { x as f32 }).collect();
        fold!(&e[..], f64, start, |m, x| least(m, x));
        fold!(&e[..], f64, start, |m, x| greatest(m, x));
        fold!(&e[..], f64, start, |m, x| if x < m { x } else { m });
        fold!(&t[..], f32, start as f32, |m, x| least(m, x));
        fold!(&t[..], f32, start as f32, |m, x| greatest(m, x));
        fold!(&t[..], f32, start as f32, |m, x| if x > m { x } else { m });
        fold!(&t[..], f32, start as f32, |m, x| least(x, m));
    }
}
