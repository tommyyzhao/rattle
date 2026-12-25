// Loops that leave early, which -O3 for arm64 goes over in blocks: `edges.py` compares this program with rustc's build of
// the same text. The first argument picks a case: a type of element, and then how the numbers lie.
use std::hint::black_box;

fn mix(mut x: u64) -> u64 {
    x = x.wrapping_add(0x9e3779b97f4a7c15);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

macro_rules! forms {
    ($name:ident, $t:ty, $k:expr) => {
        mod $name {
            use super::*;
            #[inline(never)] fn equal(a: &[$t], k: $t) -> usize { a.iter().position(|&x| x == k).unwrap_or(1000) }
            #[inline(never)] fn differs(a: &[$t], k: $t) -> usize { a.iter().position(|&x| x != k).unwrap_or(1000) }
            #[inline(never)] fn below(a: &[$t], k: $t) -> usize { a.iter().position(|&x| x < k).unwrap_or(1000) }
            #[inline(never)] fn above(a: &[$t], k: $t) -> usize { a.iter().position(|&x| x > k).unwrap_or(1000) }
            #[inline(never)] fn at_most(a: &[$t], k: $t) -> bool { a.iter().any(|&x| x <= k) }
            #[inline(never)] fn at_least(a: &[$t], k: $t) -> bool { a.iter().any(|&x| x >= k) }
            #[inline(never)] fn all_small(a: &[$t]) -> bool { a.iter().all(|&x| x < $k) }
            #[inline(never)] fn has(a: &[$t], k: $t) -> bool { a.contains(&k) }
            #[inline(never)] fn either(a: &[$t], k: $t) -> usize {
                let mut i = 0;
                while i < a.len() && a[i] != k && a[i] <= $k { i += 1; }
                i
            }
            #[inline(never)] fn masked(a: &[$t], k: $t) -> usize {
                let mut i = 1;
                while i < a.len() && (a[i] ^ k) & 12 != 0 { i += 1; }
                i
            }
            // More than one counter, and a value that the loop leaves with.
            #[inline(never)] fn counters(a: &[$t], k: $t) -> (usize, u64, $t) {
                let (mut n, mut left, mut last) = (7usize, 5000u64, k);
                for &x in a { last = x; if x == k { break; } n += 3; left -= 1; }
                (n, left, last)
            }
            // Again and again, from where the last find was.
            #[inline(never)] fn finds(a: &[$t], k: $t) -> u64 {
                let (mut i, mut sum) = (0, 0u64);
                loop {
                    while i < a.len() && a[i] != k { i += 1; }
                    if i == a.len() { return sum; }
                    sum = sum.wrapping_mul(31).wrapping_add(i as u64);
                    i += 1;
                }
            }
            #[inline(never)] unsafe fn ended(p: *const $t, k: $t) -> usize {
                let mut n = 0;
                unsafe { while *p.add(n) != k { n += 1; } }
                n
            }
            #[inline(never)] unsafe fn between(mut p: *const $t, end: *const $t, k: $t) -> usize {
                let from = p;
                unsafe { while p != end { if *p >= k { break; } p = p.add(1); } p.offset_from(from) as usize }
            }
            #[inline(never)] fn signed(a: &[$t], from: isize, to: isize, k: $t) -> isize {
                let mut i = from;
                while i < to { if a[(i + 60) as usize] == k { return i; } i += 1; }
                -1000
            }
            #[inline(never)] fn backwards(a: &[$t], k: $t) -> usize { a.iter().rposition(|&x| x == k).unwrap_or(1000) }
            // The bound stops short of the slice, or goes past it.
            #[inline(never)] fn to(a: &[$t], n: usize, k: $t) -> usize {
                let mut i = 0;
                while i < n { if a[i] == k { return i; } i += 1; }
                i + 2000
            }

            pub fn run(way: u64) {
                let mut whole: Vec<$t> = vec![3; 400];
                for start in 0..18 { for len in 0..140 {
                    let seed = mix(way << 32 | start << 16 | len);
                    let (start, len) = (start as usize, len as usize);
                    for (i, x) in whole.iter_mut().enumerate() {
                        let r = mix(seed ^ (i as u64) << 40);
                        *x = match way { 0 => 3, 1 => (r % 4) as $t, _ if r % 40 == 0 => (r >> 8) as $t, _ => 3 };
                    }
                    let k = match way { 0 => 9, _ => (seed % 7) as $t };
                    if way == 0 && len > 0 { whole[start + seed as usize % len] = k; }
                    let k = black_box(k);
                    let a = &whole[start..start + len];
                    let mut h = [
                        equal(a, k) as u64, differs(a, k) as u64, below(a, k) as u64, above(a, k) as u64, at_most(a, k) as u64,
                        at_least(a, k) as u64, all_small(a) as u64, has(a, k) as u64, either(a, k) as u64, masked(a, k) as u64,
                        finds(a, k), backwards(a, k) as u64,
                        if len >= 100 { signed(a, -60 + (seed >> 9) as isize % 50, len as isize - 60, k) as u64 } else { 0 },
                        to(a, len / 2, k) as u64, unsafe { between(a.as_ptr(), a.as_ptr().add(len), k) } as u64, 0,
                    ];
                    if a.contains(&k) { h[15] = to(a, 9999, k) as u64 + unsafe { ended(a.as_ptr(), k) } as u64; }
                    println!("{start} {len} {h:?} {:?}", counters(a, k));
                } }
                // A bound past the slice has to panic where the slice ends.
                println!("{}", to(&whole[..black_box(133)], 9999, 77));
            }
        }
    };
}

forms!(u8s, u8, 200);
forms!(i8s, i8, 100);
forms!(u16s, u16, 40000);
forms!(i16s, i16, 20000);
forms!(u32s, u32, 1 << 31);
forms!(i32s, i32, 1 << 30);
forms!(u64s, u64, 1 << 63);
forms!(i64s, i64, 1 << 62);

fn main() {
    let case: u64 = std::env::args().nth(1).map_or(0, |a| a.parse().unwrap());
    let way = case % 3;
    match case / 3 {
        0 => u8s::run(way), 1 => i8s::run(way), 2 => u16s::run(way), 3 => i16s::run(way),
        4 => u32s::run(way), 5 => i32s::run(way), 6 => u64s::run(way), _ => i64s::run(way),
    }
}
