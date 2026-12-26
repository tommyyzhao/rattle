// Loops of checked arithmetic that count on a failing check to stop them before the end of their memory. `edges.py` maps
// 64 KB at `END - 65536` before the program starts, and nothing after them, so a load too far ends the program. From
// `APART` on it maps 16 KB four times, and leaves out as much after each. The first
// argument picks a type, then a loop.
use std::hint::black_box;

const END: usize = 0x7_0001_0000;
const APART: usize = 0x7_0002_0000;

macro_rules! loops {
    ($name:ident, $t:ty) => {
        mod $name {
            use super::*;

            /// Gives the turn that fails. The turns said are more than the memory has.
            #[inline(never)] unsafe fn until(o: *mut $t, a: *const $t, b: *const $t, turns: usize, which: usize) -> usize {
                let mut s = 1 as $t;
                unsafe { match which {
                    0 => for i in 0..turns { match (*a.add(i)).checked_add(*b.add(i)) { Some(z) => *o.add(i) = z, None => return i } },
                    1 => for i in 0..turns { match s.checked_add(*a.add(i)) { Some(z) => s = z, None => return i } },
                    2 => for i in 0..turns { match (*a.add(i)).checked_mul(3) { Some(z) => *o.add(i) = z, None => return i } },
                    3 => for i in 0..turns { match (*a.add(i)).checked_mul(*b.add(i)) { Some(z) => *o.add(i) = z, None => return i } },
                    _ => for i in 0..turns {
                        // The second load comes after a check that may fail.
                        let Some(z) = (*a.add(i)).checked_add(1) else { return i };
                        let Some(z) = z.checked_sub(*b.add(i)) else { return i };
                        *o.add(i) = z;
                    },
                } }
                turns
            }

            /// The same of sums over rows, of which only the last one's end is that of the memory.
            #[inline(never)] unsafe fn rows(o: *mut $t, a: *const $t, by: usize, rows: usize, turns: usize) -> usize {
                for i in 0..turns { let mut s = 1 as $t; for k in 0..rows { match s.checked_add(unsafe { *a.add(k * by + i) }) { Some(z) => s = z, None => return i } } unsafe { *o.add(i) = s } }
                turns
            }

            fn run_rows(by: usize) {
                let size = size_of::<$t>();
                let mut o: Vec<$t> = (0..9000).map(|_| 0 as $t).collect();
                for len in (1..100).chain([1000, 2047, 2048, 2049]) {
                    for rows in [1, 2, 3] {
                        let all = (rows - 1) * by + len;
                        if all * size > 65536 { continue; }
                        let at = (END - all * size) as *mut $t;
                        for i in 0..all { unsafe { *at.add(i) = (i % 2) as $t; } }
                        unsafe { *at.add(all - 1) = <$t>::MAX; }
                        let first = unsafe { self::rows(o.as_mut_ptr(), at, by, rows, black_box(8000)) };
                        println!("{len} {rows} {first} {}", o[..first].iter().fold(0u64, |h, &x| h.wrapping_mul(31).wrapping_add(x as u64)));
                    }
                }
            }

            /// The same of rows that each have a place of their own.
            #[inline(never)] unsafe fn lists(o: *mut $t, a: &[*const $t], turns: usize) -> usize {
                for i in 0..turns { let mut s = 1 as $t; for k in 0..a.len() { match s.checked_add(unsafe { *a[k].add(i) }) { Some(z) => s = z, None => return i } } unsafe { *o.add(i) = s } }
                turns
            }

            fn run_apart(is_list: bool) {
                let size = size_of::<$t>();
                let mut o: Vec<$t> = (0..9000).map(|_| 0 as $t).collect();
                for len in (1..100).chain([1000, 1400, 2047, 2048]) {
                    for rows in [2, 3, 4] {
                        // The first row ends where nothing is mapped, and the last has the number that ends the loop.
                        let apart = 32768 - if len * size <= 11200 { 1600 } else { 0 };
                        let at = |k: usize| (APART + k * apart + 16384 - len * size) as *mut $t;
                        for k in 0..rows { for i in 0..len { unsafe { *at(k).add(i) = (i % 2) as $t; } } }
                        unsafe { *at(rows - 1).add(len - 1) = <$t>::MAX; }
                        let all: Vec<*const $t> = (0..rows).map(|k| at(k) as *const $t).collect();
                        let first = unsafe { if is_list { lists(o.as_mut_ptr(), &all, black_box(8000)) } else { self::rows(o.as_mut_ptr(), at(0), apart / size, rows, black_box(8000)) } };
                        println!("{len} {rows} {first} {}", o[..first].iter().fold(0u64, |h, &x| h.wrapping_mul(31).wrapping_add(x as u64)));
                    }
                }
            }

            /// The same going down, by which the turns get to the first number of a page that has none before it.
            #[inline(never)] unsafe fn down(o: *mut $t, a: *const $t, b: *const $t, from: usize, which: usize) -> usize {
                let mut i = from as isize;
                let mut s = 1 as $t;
                unsafe { match which {
                    0 => while i > -8000 { match (*a.offset(i)).checked_add(*b.offset(i)) { Some(z) => *o.offset(i) = z, None => break } i -= 1; },
                    1 => while i > -8000 { match s.checked_add(*a.offset(i)) { Some(z) => s = z, None => break } i -= 1; },
                    _ => while i > -8000 {
                        let Some(z) = (*b.offset(i)).checked_add(1) else { break };
                        let Some(z) = z.checked_sub(*a.offset(i)) else { break };
                        *o.offset(i) = z;
                        i -= 1;
                    },
                } }
                (from as isize - i) as usize
            }

            fn run_down() {
                let mut o: Vec<$t> = (0..18000).map(|_| 0 as $t).collect();
                let b: Vec<$t> = (0..18000).map(|i| (i % 2) as $t).collect();
                for len in (1..140).chain([1000, 1400, 2047, 2048]) {
                    for which in 0..3 {
                        let at = (APART + 32768) as *mut $t;
                        for i in 0..len { unsafe { *at.add(i) = (i % 2) as $t; } }
                        unsafe { *at = if which == 2 && <$t>::MIN != 0 { <$t>::MIN } else { <$t>::MAX }; }
                        let (o, b) = unsafe { (o.as_mut_ptr().add(9000), b.as_ptr().add(9000 + len % 2 + if which == 0 { (len + 1) % 2 } else { 0 })) };
                        let first = unsafe { down(o, at, b, black_box(len - 1), which) };
                        println!("{len} {which} {first} {}", (0..len).fold(0u64, |h, i| h.wrapping_mul(31).wrapping_add(unsafe { *o.add(i) } as u64)));
                    }
                }
            }

            /// Of rows whose last field, or first one, is the last one of the memory.
            #[inline(never)] unsafe fn apart(o: *mut $t, a: *const $t, by: usize, turns: usize, which: usize) -> usize {
                let mut s = 1 as $t;
                unsafe { match (which, by) {
                    (0, 2) => for i in 0..turns { *o.add(i) = *a.add(2 * i) ^ 1; },
                    (0, 3) => for i in 0..turns { *o.add(i) = *a.add(3 * i) ^ 1; },
                    (0, 4) => for i in 0..turns { *o.add(i) = *a.add(4 * i) ^ 1; },
                    (0, _) => for i in 0..turns { *o.add(i) = *a.add(8 * i) ^ 1; },
                    (1, 2) => for i in 0..turns { s = s.wrapping_add(*a.add(2 * i)); },
                    (1, 3) => for i in 0..turns { s = s.wrapping_add(*a.add(3 * i)); },
                    (1, 4) => for i in 0..turns { s = s.wrapping_add(*a.add(4 * i)); },
                    (1, _) => for i in 0..turns { s = s.wrapping_add(*a.add(8 * i)); },
                    (2, 2) => for i in 0..turns { match (*a.add(2 * i)).checked_add(1) { Some(z) => *o.add(i) = z, None => return i } },
                    (2, 3) => for i in 0..turns { match (*a.add(3 * i)).checked_add(1) { Some(z) => *o.add(i) = z, None => return i } },
                    (2, 4) => for i in 0..turns { match (*a.add(4 * i)).checked_add(1) { Some(z) => *o.add(i) = z, None => return i } },
                    (2, _) => for i in 0..turns { match (*a.add(8 * i)).checked_add(1) { Some(z) => *o.add(i) = z, None => return i } },
                    (3, 2) => for i in 0..turns { match s.checked_add(*a.add(2 * i)) { Some(z) => s = z, None => return i } },
                    (3, 3) => for i in 0..turns { match s.checked_add(*a.add(3 * i)) { Some(z) => s = z, None => return i } },
                    (3, 4) => for i in 0..turns { match s.checked_add(*a.add(4 * i)) { Some(z) => s = z, None => return i } },
                    (3, _) => for i in 0..turns { match s.checked_add(*a.add(8 * i)) { Some(z) => s = z, None => return i } },
                    // Going down from the last row.
                    (4, 2) => for i in (0..turns).rev() { *o.add(i) = *a.add(2 * i) ^ 1; },
                    (4, 3) => for i in (0..turns).rev() { *o.add(i) = *a.add(3 * i) ^ 1; },
                    (4, 4) => for i in (0..turns).rev() { *o.add(i) = *a.add(4 * i) ^ 1; },
                    (4, _) => for i in (0..turns).rev() { *o.add(i) = *a.add(8 * i) ^ 1; },
                    // What is stored is the last of the memory.
                    (_, 2) => for i in 0..turns { *(a as *mut $t).add(2 * i) = *o.add(i) ^ 1; },
                    (_, 3) => for i in 0..turns { *(a as *mut $t).add(3 * i) = *o.add(i) ^ 1; },
                    (_, 4) => for i in 0..turns { *(a as *mut $t).add(4 * i) = *o.add(i) ^ 1; },
                    (_, _) => for i in 0..turns { *(a as *mut $t).add(8 * i) = *o.add(i) ^ 1; },
                } }
                s as usize
            }

            fn run_apart_fields() {
                let size = size_of::<$t>();
                for len in (1..100).chain([200, 250, 256]) {
                    for by in [2, 3, 4, 8] {
                        for which in 0..6 {
                            let all = (len - 1) * by + 1;
                            if all * size > 16384 { continue; }
                            let mut o: Vec<$t> = (0..9000).map(|i| (i % 3) as $t).collect();
                            // Nothing comes before the memory either, and that is where the first row begins.
                            for at in [END - all * size, APART + 16384 - all * size, APART] {
                                let at = at as *mut $t;
                                for i in 0..all { unsafe { *at.add(i) = (i % 5 % 2) as $t; } }
                                let counts = which == 2 || which == 3;
                                if counts { unsafe { *at.add(all - 1) = <$t>::MAX; } }
                                let last = unsafe { apart(o.as_mut_ptr(), at, by, black_box(if counts { 8000 } else { len }), which) };
                                let sum = |h: u64, x: &$t| h.wrapping_mul(31).wrapping_add(*x as u64);
                                println!("{len} {by} {which} {last} {} {}", o[..len].iter().fold(0, sum), (0..all).fold(0, |h, i| sum(h, unsafe { &*at.add(i) })));
                            }
                        }
                    }
                }
            }

            pub fn run(which: usize) {
                if which == 10 { return run_apart_fields(); }
                if which == 9 { return run_down(); }
                if which >= 7 { return run_apart(which == 8); }
                if which >= 5 { return run_rows([1500, 5000][which - 5]); }
                let size = size_of::<$t>();
                let mut o: Vec<$t> = (0..9000).map(|_| 0 as $t).collect();
                let other: Vec<$t> = (0..9000).map(|i| if which == 4 { 0 } else { (i % 2 * 2) as $t }).collect();
                for len in (1..140).chain([2047, 2048, 2049, 5000]) {
                    let at = (END - len * size) as *mut $t;
                    for i in 0..len { unsafe { *at.add(i) = (i % 2) as $t; } }
                    let last = unsafe { &mut *at.add(len - 1) };
                    let turns = black_box(8000);
                    *last = <$t>::MAX;
                    let first = unsafe { until(o.as_mut_ptr(), at, other.as_ptr().add(len % 2), turns, which) };
                    // The second alone ends there. Its last number is the one that fails.
                    let mut a: Vec<$t> = (0..9000).map(|_| 1 as $t).collect();
                    a[len - 1] = if which == 4 { <$t>::MAX - 1 } else { <$t>::MAX };
                    *last = if which == 4 { 0 } else { <$t>::MAX };
                    if which == 4 { a[len - 1] = <$t>::MAX; }
                    let second = if which == 1 { 0 } else { unsafe { until(o.as_mut_ptr(), a.as_ptr(), at, turns, which) } };
                    println!("{len} {first} {second}");
                }
            }
        }
    };
}
loops!(u8s, u8);
loops!(i16s, i16);
loops!(i32s, i32);
loops!(u32s, u32);
loops!(i64s, i64);
loops!(u64s, u64);

fn main() {
    let case: usize = std::env::args().nth(1).map_or(0, |a| a.parse().unwrap());
    [u8s::run, i16s::run, i32s::run, u32s::run, i64s::run, u64s::run][case / 11](case % 11);
}
