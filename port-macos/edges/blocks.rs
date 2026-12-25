// Loops of checked arithmetic, which -O3 for arm64 does in blocks of lanes: `edges.py` compares this program with rustc's
// build of the same text. Where a turn fails, all turns before it have to be done and none after it: the loops that leave
// without a panic show what they have written. The first argument picks a type, then a loop, then where the edge lies.
use std::hint::black_box;

fn mix(mut x: u64) -> u64 {
    x = x.wrapping_add(0x9e3779b97f4a7c15);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

pub const LOOPS: usize = 32;
pub const PLACES: usize = 14;

/// The bytes as one number.
fn digest<T>(all: &[T]) -> u64 {
    let (at, len) = (all.as_ptr() as *const u8, all.len() * size_of::<T>());
    let mut sum = len as u64;
    for i in 0..len { sum = mix(sum ^ unsafe { *at.add(i) } as u64); }
    sum
}

macro_rules! loops {
    ($name:ident, $t:ty, $wide:ty) => {
        mod $name {
            use super::*;

            #[inline(never)] fn one(o: &mut [$t], a: &[$t], b: &[$t], k: $t, s: $t, which: usize) -> ($t, $t, $wide) {
                let (mut s, mut t, mut w) = (s, 0 as $t, 0 as $wide);
                macro_rules! each { (|$x:ident, $y:ident| $e:expr) => {
                    for ((o, &$x), &$y) in o.iter_mut().zip(a).zip(b) { *o = $e; }
                } }
                /// Leaves at the first turn that fails.
                macro_rules! until { (|$x:ident, $y:ident| $e:expr) => {
                    for ((o, &$x), &$y) in o.iter_mut().zip(a).zip(b) { match $e { Some(z) => *o = z, None => break } }
                } }
                match which {
                    0 => each!(|x, y| x + y),
                    1 => each!(|x, y| x - y),
                    2 => each!(|x, y| x * y),
                    3 => each!(|x, _y| x * 3 + 1),
                    4 => each!(|x, _y| (x * 3 + 7) * x - 5),
                    5 => for o in o.iter_mut() { *o += k; },
                    6 => for (o, &x) in o.iter_mut().zip(a) { *o += k * x; },
                    7 => for &x in a { s += x; },
                    8 => for (&x, &y) in a.iter().zip(b) { s += x * y; },
                    9 => for (&x, &y) in a.iter().zip(b) { let d = x - y; s += d * d; },
                    10 => for (&x, &y) in a.iter().zip(b) { let d = x - y; s += if d < 0 as $t { 0 - d } else { d }; },
                    11 => for ((o, &x), &y) in o.iter_mut().zip(a).zip(b) { s += x; t += x * x; *o = x + y; },
                    12 => for i in 0..o.len() { o[i] = a[i] + b[i]; },
                    13 => for (&x, &y) in a.iter().zip(b) { w += x as $wide * y as $wide; },
                    14 => for &x in a { w += x as $wide; s += x; },
                    15 => each!(|x, y| (x ^ y) + (x >> 1)),
                    16 => each!(|x, _y| 0 - x),
                    17 => for i in 0..a.len() { s += a[i]; if i < o.len() { o[i] = s; } },
                    18 => for (&x, &y) in a.iter().zip(b) { s += x; s += y; },
                    19 => each!(|x, y| (x - y) * 2 + k),
                    20 => until!(|x, y| x.checked_add(y)),
                    21 => until!(|x, y| x.checked_sub(y)),
                    22 => until!(|x, y| x.checked_mul(y)),
                    23 => for (o, &x) in o.iter_mut().zip(a) {
                        let Some(z) = s.checked_add(x) else { break };
                        s = z;
                        *o = x;
                    },
                    24 => for i in 0..o.len() {
                        let Some(z) = a[i].checked_mul(3).and_then(|z| z.checked_add(k)) else { return (i as $t, t, w) };
                        o[i] = z;
                    },
                    26 => for &x in a { if x % 2 == 0 { s += x; } },
                    27 => for (&x, &y) in a.iter().zip(b) { if x > y { s += x - y; } else { t += y; } },
                    28 => for (&x, &y) in a.iter().zip(b) { if x < y { w += 1; s += k; } },
                    // The vector starts small, and moves as it grows.
                    29 => { let mut all = Vec::with_capacity(4); for &x in a { all.push(x * 2 + k); } return (all.len() as $t, digest(&all) as $t, 0) }
                    30 => for i in 1..o.len() - 1 { o[i] = (a[i - 1] + a[i] + a[i + 1]) / 3; },
                    31 => for &x in a { if x != k { let Some(z) = s.checked_add(x) else { break }; s = z; } },
                    _ => for ((o, &x), &y) in o.iter_mut().zip(a).zip(b) {
                        let Some(z) = x.checked_mul(y).and_then(|z| s.checked_add(z)) else { break };
                        s = z;
                        *o = x ^ y;
                    },
                }
                (s, t, w)
            }

            /// All in one piece of memory, where what is written may lie on what is read.
            #[inline(never)] unsafe fn near(o: *mut $t, a: *const $t, b: *const $t, len: usize) {
                unsafe { for i in 0..len { *o.add(i) = *a.add(i) + *b.add(i); } }
            }

            pub fn run(which: usize, place: usize) {
                let small = |i: usize, n: u64| (mix(i as u64 ^ n << 32) % 3 + n % 2) as $t;
                // No edge: all lengths up to some blocks, and some of more than a page.
                for len in (0..100).chain([1000, 2047, 2100 + place]) {
                    if which == 30 && len < 2 { continue; }
                    let skip = len % 5;
                    let a: Vec<$t> = (0..len + skip).map(|i| small(i, 3)).collect();
                    let b: Vec<$t> = (0..len + skip).map(|i| small(i, 2) / 2).collect();
                    let mut o: Vec<$t> = (0..len).map(|i| small(i, 4)).collect();
                    if ((7..19).contains(&which) || which > 22 && which != 30) && len > 30 && size_of::<$t>() == 1 { continue; }
                    if which == 16 && <$t>::MIN == 0 { continue; }
                    let found = one(&mut o, black_box(&a[skip..]), &b[skip..], black_box(1), 0, which);
                    println!("{len} {found:?} {:x}", digest(&o));
                }
                if which == 0 {
                    for gap in 0..80usize {
                        let mut all: Vec<$t> = (0..400).map(|i| small(i, 7) % 2).collect();
                        let len = if size_of::<$t>() == 1 { 90 } else { 200 };
                        let at = all.as_mut_ptr();
                        // The one written lies up to 40 behind or before the first that is read.
                        unsafe { near(at.add(60 + gap - 40), at.add(60), at.add(300 - gap), len.min(100 + gap)); }
                        println!("{gap} {:x}", digest(&all));
                    }
                }
                // One edge, or some that lie near.
                let len = 150 + 700 * (place % 3);
                let at = [0, 1, 15, 16, 17, 31, 32, 40, 63, 64, 77, 100, 128, 149][place] + if place % 3 == 2 { 600 } else { 0 };
                let mut a: Vec<$t> = (0..len).map(|i| small(i, 3)).collect();
                let mut b: Vec<$t> = (0..len - 1 + place % 2).map(|i| small(i, 2) / 2).collect();
                let mut o: Vec<$t> = (0..len).map(|i| small(i, 4)).collect();
                let (low, high) = (<$t>::MIN, <$t>::MAX);
                let root = (high as f64).sqrt() as $t;
                let (x, y) = match which {
                    1 | 9 | 10 | 19 | 21 => if place % 2 == 0 { (low, 1) } else { (low + 1, 2) },
                    2 | 8 | 22 | 25 => (root + 1, root + 1),
                    3 | 24 => (high / 3 + (place % 2) as $t, 0),
                    4 => (root, 0),
                    6 => (high - 1, 0),
                    16 => (low, 0),
                    _ => (high, (place % 2) as $t),
                };
                if place != 13 {
                    a[at] = x;
                    if at < b.len() { b[at] = y; }
                    if at + 3 < b.len() { a[at + 3] = x; b[at + 3] = y; }
                    if place % 4 == 1 { a.swap(at + 1, at + 3); }
                    if which == 5 { o[at] = high; }
                }
                // A sum that comes to its end just there.
                let mut s = 0 as $t;
                if ((7..19).contains(&which) || [23, 25, 26, 27, 28, 31].contains(&which)) && place % 2 == 0 {
                    a[at] = small(at, 3);
                    a[at + 3] = small(at, 5);
                    let k = if place % 5 == 4 { 1 } else { 2 };
                    // What a turn adds, if the loop adds on some turns only.
                    let added = |i: usize| match which {
                        26 => if a[i] % 2 == 0 { a[i] } else { 0 },
                        27 => if a[i] > b[i] { a[i] - b[i] } else { 0 },
                        28 => if a[i] < b[i] { k } else { 0 },
                        31 => if a[i] != k { a[i] } else { 0 },
                        _ => a[i],
                    };
                    s = high;
                    for i in 0..at.min(b.len()) { s = s.wrapping_sub(added(i)); }
                }
                let found = one(&mut o, black_box(&a), &b, black_box(if place % 5 == 4 { 1 } else { 2 }), s, which);
                println!("{found:?} {:x}", digest(&o));
            }
        }
    };
}
loops!(i8s, i8, i32);
loops!(u8s, u8, u32);
loops!(i16s, i16, i64);
loops!(u16s, u16, u32);
loops!(i32s, i32, i64);
loops!(u32s, u32, u64);
loops!(i64s, i64, i64);
loops!(u64s, u64, u64);

fn main() {
    let case: usize = std::env::args().nth(1).map_or(0, |a| a.parse().unwrap());
    let run = [i8s::run, u8s::run, i16s::run, u16s::run, i32s::run, u32s::run, i64s::run, u64s::run][case / PLACES / LOOPS];
    run(case / PLACES % LOOPS, case % PLACES);
}
