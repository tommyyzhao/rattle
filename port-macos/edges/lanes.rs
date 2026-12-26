// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! What arm64 does on lanes in other steps than x86-64: quotients by numbers of each kind, products of 64 bits, counts of
//! bits, and sums of narrow numbers. Each is also done one by one.

use std::hint::black_box;

fn mix(mut x: u64) -> u64 {
    x = x.wrapping_add(0x9e3779b97f4a7c15);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

macro_rules! each {
    ($a:expr, $from:ty, $to:ty, |$x:ident| $e:expr) => {{
        #[inline(never)] fn lanes(o: &mut [$to], a: &[$from]) { for (o, &$x) in o.iter_mut().zip(a) { *o = $e; } }
        #[inline(never)] fn total(a: &[$from]) -> u64 { let mut s = 0u64; for &$x in a { let y: $to = $e; s = s.wrapping_add(y as u64); } s }
        #[inline(never)] fn one($x: $from) -> $to { $e }
        let a = $a;
        let mut o = vec![<$to>::default(); a.len()];
        lanes(&mut o, a);
        let (mut h, mut s) = (0u64, 0u64);
        for (&x, &y) in a.iter().zip(&o) {
            let z = one(black_box(x));
            if y != z { println!("line {}: {:?} gives {:?} on lanes, and {:?}", line!(), x, y, z); }
            h = mix(h ^ y as u64);
            s = s.wrapping_add(z as u64);
        }
        if s != total(a) { println!("line {}: {} in all, and {}", line!(), total(a), s); }
        println!("{} {:x} {:x}", line!(), h, s);
    }};
}
macro_rules! divided { ($a:expr, $t:ty, $($d:expr)*) => { $( each!($a, $t, $t, |x| x / $d); each!($a, $t, $t, |x| x % $d); )* } }

fn main() {
    let case: u64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let len = (mix(case) % 9 * 23 + mix(case + 1) % 40) as usize;
    // Near a multiple of a divisor, near an end, small, or any.
    let near = |i: usize| {
        let (x, y) = (mix(case * 999 + i as u64), mix(case + i as u64 * 77));
        let d = [3, 5, 7, 10, 14, 100, 641, 1_000_000_007, 0x7fff_ffff, 0x8000_0001, 0xffff_ffff][(y % 11) as usize];
        match y >> 8 & 7 { 0 => x >> (y >> 16 & 63), 1 => (y >> 16 & 7).wrapping_sub(4), 2 | 3 => ((x % ((1 << 32) / d + 1)) * d).wrapping_add(y >> 16 & 3).wrapping_sub(2), 4 => (1u64 << (y >> 16 & 63)).wrapping_sub(y >> 24 & 1), _ => x }
    };
    let l: Vec<u64> = (0..len).map(near).collect();
    let u: Vec<u32> = l.iter().map(|&x| x as u32).collect();
    let w: Vec<i32> = l.iter().map(|&x| x as i32).collect();
    let h: Vec<u16> = l.iter().map(|&x| x as u16).collect();
    let b: Vec<u8> = l.iter().map(|&x| x as u8).collect();
    let (l, u, w, h, b) = (&l[..], &u[..], &w[..], &h[..], &b[..]);
    divided!(u, u32, 1 2 3 5 6 7 9 10 11 14 16 25 28 100 125 641 1000 65535 65536 65537 1_000_000_007 0x7fff_ffff 0x8000_0000 0x8000_0001 0xffff_fffe 0xffff_ffff);
    divided!(w, i32, 1 2 3 5 6 7 10 14 100 641 1000 65537 1_000_000_007 0x7fff_ffff);
    divided!(h, u16, 3 7 10 100 641 0x7fff 0xffff);
    divided!(b, u8, 3 7 10 100 255);
    each!(h, u16, u32, |x| x as u32 / 7 + x as u32 % 10);
    each!(u, u32, u64, |x| (x / 10 + x % 7) as u64);
    each!(l, u64, u64, |x| x.wrapping_mul(0xbf58476d1ce4e5b9));
    each!(l, u64, u64, |x| x.wrapping_mul(x));
    each!(l, u64, u64, |x| (x ^ x >> 30).wrapping_mul(0x1_0000_0001) ^ x >> 27);
    each!(l, u64, u64, |x| x.count_ones() as u64);
    each!(u, u32, u64, |x| x as u64);
    each!(h, u16, u32, |x| x as u32);
    each!(h, u16, u64, |x| x as u64);
    let i: Vec<i16> = l.iter().map(|&x| x as i16).collect();
    each!(w, i32, i64, |x| x as i64);
    each!(w, i32, i64, |x| (x ^ 5) as i64);
    each!(&i[..], i16, i32, |x| x as i32);
    each!(&i[..], i16, i64, |x| x as i64);
    each!(l, u64, u64, |x| (x | !0xf0).count_ones() as u64);
    each!(l, u64, u64, |x| (x.count_ones() + (x ^ x << 1).count_ones()) as u64);
    each!(u, u32, u32, |x| x.count_ones());
    each!(h, u16, u32, |x| x.count_ones());
    each!(b, u8, u32, |x| x.count_ones());
    each!(b, u8, u64, |x| x as u64);
    each!(h, u16, u64, |x| x as u64);
    each!(u, u32, u64, |x| x as u64);
    each!(w, i32, i64, |x| x as i64);
    each!(b, u8, u32, |x| x as u32 * 3);
    each!(h, u16, u32, |x| x as u32 & 0x7fff);
}
