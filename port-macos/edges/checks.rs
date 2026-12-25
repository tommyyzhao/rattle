// Loops with several overflow checks a turn, which -O3 for arm64 joins into one: `edges.py` compares this program with
// rustc's build of the same text. The first of the checks that fail has to be the one that panics, so the place of the
// panic counts too. The first argument picks a type, then a formula, then the numbers.
use std::hint::black_box;

fn mix(mut x: u64) -> u64 {
    x = x.wrapping_add(0x9e3779b97f4a7c15);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

pub const FORMULAS: usize = 15;
pub const SEEDS: usize = 12;

macro_rules! forms {
    ($name:ident, $t:ty, $far:expr, $back:expr, $root:expr) => {
        mod $name {
            use super::*;

            /// Small numbers, and here and there one at an edge.
            fn number(x: u64, often: u64) -> $t {
                let edges: [$t; 14] = [
                    <$t>::MIN, <$t>::MIN + 1, <$t>::MIN / 2, <$t>::MAX, <$t>::MAX - 1, <$t>::MAX / 2, <$t>::MAX / 2 + 1,
                    $root, $root + 1, $root - 1, $root * 2, <$t>::MAX / 3, 0, 1,
                ];
                if mix(x) % often == 0 { edges[(mix(x ^ 77) % 14) as usize] } else { (mix(x ^ 99) % 6) as $t }
            }

            #[inline(never)] fn nearest(a: &[($t, $t)], k: ($t, $t)) -> (usize, $t) {
                let (mut at, mut best) = (0, <$t>::MAX);
                for (i, &(x, y)) in a.iter().enumerate() {
                    let (dx, dy) = (k.0 - x, k.1 - y);
                    let d = dx * dx + dy * dy;
                    if d < best { best = d; at = i; }
                }
                (at, best)
            }
            #[inline(never)] fn farthest(a: &[$t], b: &[$t], k: $t, form: usize) -> (usize, $t) {
                macro_rules! most { (|$x:ident, $y:ident| $e:expr) => {{
                    let (mut at, mut most) = (0, <$t>::MIN);
                    for i in 0..a.len().min(b.len()) {
                        let ($x, $y) = (a[i], b[i]);
                        let v = $e;
                        if v > most { most = v; at = i; }
                    }
                    (at, most)
                }} }
                match form {
                    1 => most!(|x, y| x + y + k),
                    2 => most!(|x, y| x * y * k),
                    3 => most!(|x, y| (x * 3 + 7) * k - y * y),
                    4 => most!(|x, y| (x - y) * (x - y) * 5),
                    // The square of the least sum is 0 in twice the bits.
                    5 => most!(|x, y| (x + y) * (x + y)),
                    6 => most!(|x, y| (x + $far) * (x + $far) + y),
                    7 => most!(|x, y| x * x + y * y + k * k),
                    // One past the most, times -1, is the least.
                    8 => most!(|x, y| (x + 1) * $back + (y - 1) * $back),
                    9 => most!(|x, y| x * y * (x * y) + k),
                    10 => most!(|x, y| (x + y) * 2 - (x - y) * 3),
                    11 => most!(|x, y| { let d = x + k; (d ^ y) + (d >> 1) + (d & 7) * y }),
                    12 => most!(|x, y| (x * x + y * y) * 3 - (k - x) - (k - y)),
                    13 => most!(|x, _y| (x + $far) * (x + $far)),
                    _ => most!(|x, y| (x + y) * (x + y)),
                }
            }

            pub fn run(form: usize, seed: u64) {
                for turn in 0..40u64 {
                    // The first turns have few edges, or none.
                    let often = 400 >> (turn / 6);
                    let at = |i: u64, n: u64| number(mix(seed << 32 | turn << 16 | i) ^ n, often);
                    let mut a: Vec<$t> = (0..60).map(|i| at(i, 1)).collect();
                    let mut b: Vec<$t> = (0..60).map(|i| at(i, 2)).collect();
                    if form >= 13 {
                        // Sums that are small, but for one that is twice the least number: in 64 bits its square is 0.
                        let least = if turn > 1 { (mix(seed ^ turn) % 60) as usize } else { 60 };
                        for i in 0..60 {
                            let z = if i == least { 0 } else { 1 + (mix(seed << 8 | i as u64) % 5) as $t };
                            a[i] = if form == 13 { ($far as $t).wrapping_sub(z) } else if z == 0 { $far } else { z };
                            b[i] = if z == 0 { $far } else { z };
                        }
                    }
                    let k = (at(100, 3), at(101, 4));
                    let found = if form == 0 {
                        nearest(&a.iter().copied().zip(b).collect::<Vec<_>>(), black_box(k))
                    } else {
                        farthest(&a, &b, black_box(k.0), form)
                    };
                    println!("{turn} {found:?}");
                }
            }
        }
    };
}
forms!(i8s, i8, i8::MIN, -1, 11);
forms!(u8s, u8, 128, 1, 15);
forms!(i16s, i16, i16::MIN, -1, 181);
forms!(u16s, u16, 32768, 1, 255);
forms!(i32s, i32, i32::MIN, -1, 46340);
forms!(u32s, u32, 2147483648, 1, 65535);
forms!(i64s, i64, i64::MIN, -1, 3037000499);
forms!(u64s, u64, 9223372036854775808, 1, 4294967295);

fn main() {
    let case: usize = std::env::args().nth(1).map_or(0, |a| a.parse().unwrap());
    let run = [i8s::run, u8s::run, i16s::run, u16s::run, i32s::run, u32s::run, i64s::run, u64s::run][case / FORMULAS / SEEDS];
    run(case / SEEDS % FORMULAS, (case % SEEDS) as u64);
}
