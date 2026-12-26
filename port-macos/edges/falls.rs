// Loops of checked arithmetic that go down in memory. As in blocks.rs, those that leave without a panic show what they
// have written. Here what they store may also lie on either side of what they load, at any distance. The first argument
// picks a type, then a loop, then the numbers.
use std::hint::black_box;

fn mix(mut x: u64) -> u64 {
    x = x.wrapping_add(0x9e3779b97f4a7c15);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

const LOOPS: usize = 24;
const PLACES: usize = 10;

macro_rules! loops {
    ($name:ident, $t:ty, $wide:ty) => {
        mod $name {
            use super::*;

            /// Gives a number, and the turn that the loop left by.
            #[inline(never)] fn one(d: &mut [$t], a: &[$t], b: &[$t], w: usize, n: usize, k: $t, which: usize) -> ($wide, usize) {
                let mut s = 0 as $wide;
                match which {
                    0 => for i in (w..n).rev() { d[i] = d[i].max(d[i - w] + k); },
                    1 => for i in (0..n).rev() { d[i + w] = d[i] + k; },
                    2 => for i in (0..n).rev() { d[i] = d[i + w] + k; },
                    3 => for i in (0..n).rev() { d[i] = a[i] + b[i]; },
                    4 => for i in (0..n).rev() { match a[i].checked_add(b[i]) { Some(z) => d[i] = z, None => return (s, i) } },
                    5 => for i in (0..n).rev() { match a[i].checked_sub(b[i]) { Some(z) => d[i] = z, None => return (s, i) } },
                    6 => for i in (w..n).rev() { match d[i - w].checked_add(a[i]) { Some(z) => d[i] = z, None => return (s, i) } },
                    7 => for i in (0..n).rev() { match d[i].checked_add(k) { Some(z) => d[i + w] = z, None => return (s, i) } },
                    8 => for i in (0..n).rev() { s += a[i] as $wide * b[i] as $wide; },
                    9 => { let mut t = 0 as $t; for i in (0..n).rev() { t += a[i]; } s = t as $wide; },
                    10 => { let mut t = 0 as $t; for i in (0..n).rev() { match t.checked_add(a[i]) { Some(z) => { t = z; d[i] = z; } None => return (t as $wide, i) } } },
                    11 => { let mut i = n; while i > w { i -= 1; d[i] = a[i] + k; } },
                    12 => { let mut i = n; while i >= 1 { d[i] = a[i] - b[i]; i -= 1; } },
                    13 => { let mut i = n; while i >= w + 1 { d[i] = d[i - 1] + a[i - w]; i -= 1; } },
                    14 => for (o, (&x, &y)) in d.iter_mut().zip(a.iter().zip(b)).rev() { *o = x + y; },
                    15 => for i in (w..=n).rev() { d[i] = d[i].min(d[i - w] + a[n - i]); },
                    16 => for i in (0..n).rev() { d[i] = a[i] + 1; d[i + w] = b[i]; },
                    // The only end is past the least number.
                    17 => { let mut i = n.wrapping_sub(1); while i < n { match a[i].checked_add(b[i]) { Some(z) => d[i] = z, None => return (s, i) } i = i.wrapping_sub(1); } },
                    18 => { let mut i = n.wrapping_sub(1); while i < a.len() { d[i] = d[i] + b[i]; i = i.wrapping_sub(1); } },
                    // The first turns may be past the end of `a`.
                    19 => for i in (0..n + w).rev() { if i < d.len() { d[i] = a[i] + k; } },
                    20 => for i in (0..n).rev() { d[i] = a[i] + d[w]; },
                    21 => for i in (0..n).rev() { match a[i].checked_add(10) { Some(z) => d[i] = z, None => return (s, i) } },
                    22 => for i in (0..n).rev() { match a[i].checked_sub(3) { Some(z) => d[i] = z, None => return (s, i) } },
                    _ => for i in (0..n).rev() { if a[i] > k { d[i] = a[i] - k; } else { d[i] = b[i] + 1; } },
                }
                (s, n)
            }

            pub fn run(which: usize, place: usize) {
                let r = |i: u64| mix(i + (which * 64 + place) as u64 * 100_003);
                let most = <$t>::MAX as u64;
                for turn in 0..160u64 {
                    let n = (r(turn * 7) % if turn % 4 == 0 { 400 } else { 90 }) as usize;
                    let w = match turn % 3 { 0 => r(turn * 7 + 1) as usize % 6, 1 => r(turn * 7 + 1) as usize % 70, _ => r(turn * 7 + 1) as usize % (n + 1) };
                    let low = |i: u64| (r(turn * 1000 + i) % 7) as $t;
                    let mut a: Vec<$t> = (0..n + 1).map(|i| low(i as u64)).collect();
                    let mut b: Vec<$t> = (0..n + 1).map(|i| low(i as u64 + 500) / 4 as $t).collect();
                    if matches!(which, 5 | 12 | 22) { for x in &mut a { *x += 3 as $t; } }
                    let mut d: Vec<$t> = (0..n + 1 + n.max(w)).map(|i| low(i as u64 + 900)).collect();
                    // Some turn fails, wherever it is. That may end the program, so then it is the last call.
                    let goes_on = matches!(which, 4..=7 | 10 | 17 | 21 | 22);
                    if (goes_on && turn % 5 != 0 || turn == 159) && n > 0 {
                        let at = r(turn * 7 + 2) as usize % n;
                        match r(turn * 7 + 3) % 4 { 0 => { a[at] = most as $t; b[at] = 1 as $t; } 1 => { b[at] = most as $t; a[at] = 1 as $t; } 2 => { d[at] = most as $t; } _ => { a[at] = 0 as $t; b[at] = most as $t; } }
                    }
                    if matches!(which, 21 | 22) && n > 0 {
                        for nth in 0..turn % 3 { a[r(turn * 7 + 5 + nth) as usize % n] = if which == 21 { <$t>::MAX - 11 + (r(turn + nth) % 3) as $t } else { <$t>::MIN + 1 + (r(turn + nth) % 3) as $t }; }
                    }
                    let w = if which == 19 && turn != 159 { w % 2 } else { w };
                    let k = (r(turn * 7 + 4) % 4) as $t;
                    let out = one(&mut d, black_box(&a), black_box(&b), black_box(w), black_box(n), k, which);
                    println!("{turn} {n} {w} {:?} {:x}", out, d.iter().fold(7u64, |h, &x| mix(h ^ x as u64)));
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

fn main() {
    let case: usize = std::env::args().nth(1).map_or(0, |a| a.parse().unwrap());
    let (which, place) = (case / PLACES % LOOPS, case % PLACES);
    [u8s::run, i16s::run, u16s::run, i32s::run, u32s::run, i64s::run, u64s::run][case / PLACES / LOOPS](which, place);
}
