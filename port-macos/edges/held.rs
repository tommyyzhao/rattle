// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! Loops with overflow checks that store nothing: totals of long arrays that come near their limits or pass them, at
//! any turn, for a while or for good, and values whose own checks fail.

use std::hint::black_box;

fn mix(mut x: u64) -> u64 {
    x = x.wrapping_add(0x9e3779b97f4a7c15);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

#[inline(never)] fn sum(a: &[i32], start: i32) -> i32 { let mut s = start; for &x in a { s += x; } s }
#[inline(never)] fn sum_u32(a: &[u32], start: u32) -> u32 { let mut s = start; for &x in a { s += x; } s }
#[inline(never)] fn sum_i64(a: &[i64], start: i64) -> i64 { let mut s = start; for &x in a { s += x; } s }
#[inline(never)] fn sum_u64(a: &[u64], start: u64) -> u64 { let mut s = start; for &x in a { s += x; } s }
// Written out, as Rattle's library says nothing of where `abs` overflows.
#[inline(never)] fn magnitudes(a: &[i32], start: i32) -> i32 { let mut s = start; for &x in a { s += if x < 0 { -x } else { x }; } s }
#[inline(never)] fn apart(a: &[i32], b: &[i32], start: i32) -> i32 { let mut s = start; for (&x, &y) in a.iter().zip(b) { let d = x - y; s += if d < 0 { -d } else { d }; } s }
#[inline(never)] fn differences(a: &[i32], b: &[i32], start: i32) -> i32 { let mut s = start; for (&x, &y) in a.iter().zip(b) { s += x - y; } s }
#[inline(never)] fn sums(a: &[i32], b: &[i32], start: i32) -> i32 { let mut s = start; for (&x, &y) in a.iter().zip(b) { s += x + y; } s }
#[inline(never)] fn squares(a: &[i32], start: i32) -> i32 { let mut s = start; for &x in a { s += x * x; } s }
#[inline(never)] fn dot(a: &[i32], b: &[i32], start: i32) -> i32 { let mut s = start; for (&x, &y) in a.iter().zip(b) { s += x * y; } s }
#[inline(never)] fn dist2(a: &[i32], b: &[i32], start: i64) -> i64 { let mut s = start; for (&x, &y) in a.iter().zip(b) { let d = x - y; let q = d * d; s += q as i64; } s }
#[inline(never)] fn wide(a: &[i32], start: i64) -> (i64, i64) { let (mut s, mut q) = (start, start); for &x in a { s += x as i64; q += x as i64 * x as i64; } (s, q) }
#[inline(never)] fn even(a: &[i32], start: i32) -> i32 { let mut s = start; for &x in a { if x % 2 == 0 { s += x; } } s }
#[inline(never)] fn low(a: &[i32], start: i32) -> i32 { let mut s = start; for &x in a { s += x & 0xffff; } s }
#[inline(never)] fn two(a: &[i32], b: &[i32], start: i32) -> (i32, i32) { let (mut s, mut t) = (start, start); for (&x, &y) in a.iter().zip(b) { s += x; let d = y - x; t += if d < 0 { -d } else { d }; } (s, t) }
#[inline(never)] fn tested(a: &[i32], b: &[i32], start: i32) -> i32 { let mut s = start; for i in 0..a.len() { s += a[i] * 3 - b[i]; } s }
#[inline(never)] fn back(a: &[i32], start: i32) -> i32 { let mut s = start; for &x in a.iter().rev() { s += x; } s }

fn main() {
    let case: u64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let r = |k: u64| mix(case * 1000 + k);
    let len = [40, 100, 1000, 4097, 5000, 9000][(r(1) % 6) as usize] + (r(2) % 40) as usize;
    let skip = (r(3) % 9) as usize;
    let kind = (case % 17) as usize;
    // How large the numbers are, so that totals stay within their limits, come near them, or pass them.
    let limit: u64 = match kind { 8 | 9 | 10 => 1 << (4 + r(4) % 13), _ => 1 << (8 + r(4) % 24) };
    let sign = r(5) % 3;
    let mut a: Vec<i32> = (0..len + skip).map(|i| {
        let x = (mix(i as u64 + case * 77) % limit) as i32;
        match sign { 0 => x, 1 => -x, _ => if i % 2 == 0 { x } else { -x } }
    }).collect();
    let mut b: Vec<i32> = (0..len + skip).map(|i| (mix(i as u64 + case * 99) % limit) as i32 / 2 - (limit / 4) as i32).collect();
    // One or two numbers that stand out.
    let at = |k: u64| skip + (r(k) % len as u64) as usize;
    let odd = [i32::MIN, i32::MAX, i32::MIN + 1, i32::MAX - 5, 1 << 30, -(1 << 30), 46341, -46341, 46340][(r(6) % 9) as usize];
    match r(7) % 4 {
        0 => {}
        1 => a[at(8)] = odd,
        2 => b[at(8)] = odd,
        _ => { a[at(8)] = odd; a[at(9)] = odd.wrapping_neg(); }
    }
    let total: i64 = a[skip..].iter().map(|&x| x as i64).sum();
    // So that the last total is at the limit, or one past it.
    let start = match r(10) % 6 {
        0 => 0,
        1 => i32::MAX as i64 - total,
        2 => i32::MAX as i64 - total + 1,
        3 => i32::MIN as i64 - total,
        4 => i32::MIN as i64 - total - 1,
        _ => r(11) as i32 as i64 / 2,
    }.clamp(i32::MIN as i64, i32::MAX as i64) as i32;
    let (a, b) = (black_box(&a[skip..]), black_box(&b[skip..]));
    println!("{kind} {len} {start}");
    match kind {
        0 => println!("{}", sum(a, start)),
        1 => { let u: Vec<u32> = a.iter().map(|&x| x.unsigned_abs()).collect(); let all: u64 = u.iter().map(|&x| x as u64).sum();
            println!("{}", sum_u32(&u, if start % 2 == 0 { 0 } else { (u32::MAX as u64 + start as u64 % 3).saturating_sub(1 + all) as u32 })) }
        2 => { let w: Vec<i64> = a.iter().map(|&x| (x as i64) << 20).collect(); let all: i64 = w.iter().sum();
            println!("{}", sum_i64(&w, if all > 0 { i64::MAX - all + r(12) as i64 % 2 } else { i64::MIN - all + r(12) as i64 % 2 })) }
        3 => { let w: Vec<u64> = a.iter().map(|&x| (x.unsigned_abs() as u64) << 20).collect(); let all: u64 = w.iter().sum(); println!("{}", sum_u64(&w, u64::MAX - all + r(12) % 2)) }
        4 => println!("{}", magnitudes(a, start)),
        5 => println!("{}", apart(a, b, start)),
        6 => println!("{}", differences(a, b, start)),
        7 => println!("{}", sums(a, b, start)),
        8 => println!("{}", squares(a, start)),
        9 => println!("{}", dot(a, b, start)),
        10 => println!("{}", dist2(a, b, start as i64)),
        11 => println!("{:?}", wide(a, start as i64)),
        12 => println!("{}", even(a, start)),
        13 => println!("{}", low(a, start)),
        14 => println!("{:?}", two(a, b, start)),
        15 => println!("{}", tested(a, b, start)),
        _ => println!("{}", back(a, start)),
    }
}
