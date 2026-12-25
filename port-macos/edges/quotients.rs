// Quotients and remainders of lanes by constants, which -O3 for arm64 takes from products: `edges.py` compares this program
// with rustc's build of the same text. The numbers lie at multiples of the divisor, at the ends of the type, and anywhere.
// The first argument picks the divisor.
use std::hint::black_box;

fn mix(mut x: u64) -> u64 {
    x = x.wrapping_add(0x9e3779b97f4a7c15);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

macro_rules! by {
    ($($d:literal)*) => {
        fn run(which: usize) {
            let mut nth = 0;
            $(if nth == which {
                #[inline(never)] fn signed(q: &mut [i32], r: &mut [i32], a: &[i32], k: i32) {
                    for ((q, r), &x) in q.iter_mut().zip(r).zip(a) { *q = x / $d + k; *r = x % $d + k; }
                }
                #[inline(never)] fn unsigned(q: &mut [u32], r: &mut [u32], a: &[u32], k: u32) {
                    for ((q, r), &x) in q.iter_mut().zip(r).zip(a) { *q = x / $d + k; *r = x % $d + k; }
                }
                let number = |i: u64| {
                    let near = (mix(i) as u32 / $d * $d).wrapping_add(i as u32 % 3).wrapping_sub(1);
                    match i % 5 { 0 => mix(i) as u32, 1 => 0u32.wrapping_sub(near), 2 => (i as u32 / 5).wrapping_sub(50) ^ (1 << 31), _ => near }
                };
                let a: Vec<u32> = (0..20000).map(number).collect();
                let b: Vec<i32> = a.iter().map(|&x| x as i32).collect();
                let (mut q, mut r) = (vec![0u32; a.len()], vec![0u32; a.len()]);
                let (mut p, mut s) = (vec![0i32; a.len()], vec![0i32; a.len()]);
                unsigned(&mut q, &mut r, &a, black_box(0));
                signed(&mut p, &mut s, &b, black_box(0));
                let mut sum = 0;
                for i in 0..a.len() {
                    for x in [q[i], r[i], p[i] as u32, s[i] as u32] { sum = mix(sum ^ x as u64); }
                    // The same by the processor's division.
                    assert!(q[i] == a[i] / black_box($d) && r[i] == a[i] % black_box($d));
                    assert!(p[i] == b[i] / black_box($d) && s[i] == b[i] % black_box($d));
                }
                println!("{} {sum:x}", $d);
            } nth += 1;)*
            let _ = nth;
        }
    };
}
by!(3 5 6 7 9 10 11 13 25 60 100 125 641 1000 3600 65535 65537 1000003 6700417 715827883 1000000007 1431655765 2147483647);

fn main() { run(std::env::args().nth(1).map_or(0, |a| a.parse().unwrap())); }
