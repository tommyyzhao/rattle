// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! Loops whose turns leave a state to the next one: a byte after an escape, a line within a comment, a flag that is set
//! once. The bytes that change the state are rare, or each one is such a byte, or they come in runs.

use std::hint::black_box;

fn mix(mut x: u64) -> u64 {
    x = x.wrapping_add(0x9e3779b97f4a7c15);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

#[inline(never)] fn closing(a: &[u8], quote: u8) -> Option<usize> {
    let mut escaped = false;
    for i in 1..a.len() { if escaped { escaped = false; } else if a[i] == quote { return Some(i); } else { escaped = a[i] == b'\\'; } }
    None
}
#[inline(never)] fn unescaped(a: &[u8], mut escaped: bool) -> (usize, bool) {
    let mut n = 0;
    for &x in a { if escaped { escaped = false; } else if x == b'\\' { escaped = true; } else { n += 1; } }
    (n, escaped)
}
#[inline(never)] fn after(a: &[u8], mut state: u32) -> (usize, u32) {
    let mut i = 0;
    while i < a.len() { if state == 7 { state = 3; } else if a[i] == b'"' { break; } i += 1; }
    (i, state)
}
#[inline(never)] fn outside(a: &[u8]) -> (u64, bool) {
    let (mut sum, mut inside) = (0u64, false);
    for &x in a { if x == b'"' { inside = !inside; } else if !inside { sum += x as u64; } }
    (sum, inside)
}
#[inline(never)] fn words(a: &[u8]) -> u32 {
    let (mut n, mut was) = (0, false);
    for &x in a { let is = x != b' '; if is && !was { n += 1; } was = is; }
    n
}
#[inline(never)] fn once(a: &[u8], start: u64) -> (u64, u64) {
    let (mut factor, mut sum) = (start, 0u64);
    for &x in a { sum = sum.wrapping_add(x as u64 * factor); factor = 2; }
    (sum, factor)
}
#[inline(never)] fn since(a: &[i32], limit: i32) -> (i32, i32) {
    let (mut sum, mut last) = (0i32, limit);
    for &x in a { if x > limit { last = 1; } else { sum += last & 1; last = 2; } }
    (sum, last)
}
#[inline(never)] fn marks(a: &[i32], limit: i32, to: &mut [i32]) -> i32 {
    let mut state = 5;
    for (x, y) in a.iter().zip(to) { *y = *x + state; if *x > limit { state = 0; } else { state = 5; } }
    state
}
#[inline(never)] fn depth(a: &[u8], mut open: u32) -> Option<usize> {
    for i in 0..a.len() { if a[i] == b'{' { open += 1; } else if a[i] == b'}' { open -= 1; if open == 0 { return Some(i); } } }
    None
}
#[inline(never)] fn top(a: &[f64], start: f64) -> (f64, u32) {
    let (mut most, mut seen) = (start, 9);
    for &x in a { if x > most { most = x; seen = 1; } else { seen = 4; } }
    (most, seen)
}
#[inline(never)] fn runs(a: &[i32]) -> (u32, u32) {
    let (mut run, mut most) = (0u32, 0u32);
    for &x in a { if x == 0 { run += 1; most = most.max(run); } else { run = 0; } }
    (run, most)
}

fn main() {
    let case: u64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let r = |k: u64| mix(case * 1000 + k);
    let len = [0, 1, 63, 130, 300, 1000, 4097, 20000][(r(1) % 8) as usize] + (r(2) % 70) as usize;
    let rare = [1, 2, 9, 300, 5000, u64::MAX][(r(3) % 6) as usize];
    let special = [b'\\', b'"', b' ', b'{', b'}', 0];
    let own = special[(r(4) % 6) as usize];
    let a: Vec<u8> = (0..len as u64 + 5).map(|i| {
        let x = mix(i ^ case * 77);
        if x % rare == 0 { if case % 3 == 0 { own } else { special[(x >> 40) as usize % 6] } } else if case % 5 == 4 && (i / 100) % 3 == 1 { own } else { b'a' + (x >> 50) as u8 % 20 }
    }).collect();
    let skip = (r(5) % 5) as usize;
    let a = &a[skip..];
    let w: Vec<i32> = a.iter().map(|&x| if x < b'a' { 1000 } else { (x % 5) as i32 * (case % 2) as i32 }).collect();
    let d: Vec<f64> = w.iter().enumerate().map(|(i, &x)| if x == 1000 { i as f64 } else { -(x as f64) }).collect();
    println!("{:?} {:?} {:?}", closing(a, b'"'), closing(a, b'\''), closing(a, own));
    println!("{:?} {:?}", unescaped(a, false), unescaped(a, true));
    println!("{:?} {:?} {:?}", after(a, 7), after(a, 3), after(a, 0));
    println!("{:?} {} {:?} {:?}", outside(a), words(a), once(a, 1), once(a, 2));
    println!("{:?} {:?} {:?}", since(&w, 10), since(&w, 0), since(&w, -1));
    let mut to = vec![0; w.len()];
    println!("{} {}", marks(&w, 10, &mut to), to.iter().fold(0u64, |h, &x| mix(h ^ x as u64)));
    println!("{:?} {:?} {:?} {:?}", depth(a, 1 << 30), top(&d, -1e9), top(&d, 0.5), runs(&w));
    // One by one, for this program's own sake.
    let (mut escaped, mut found) = (false, None);
    for i in 1..a.len() { let x = black_box(a[i]); if escaped { escaped = false; } else if x == b'\'' { found = Some(i); break; } else { escaped = x == b'\\'; } }
    assert!(found == closing(a, b'\''));
}
