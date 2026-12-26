// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! Loops with a bounds check for each of many places that a turn reads, as those over rows of a picture, where the
//! places may begin before the slice or end after it, and loops that go one of two ways by where they are.

use std::hint::black_box;

fn mix(mut x: u64) -> u64 {
    x = x.wrapping_add(0x9e3779b97f4a7c15);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

macro_rules! ranges {
    ($name:ident, $t:ty, $add:expr, $mul:expr) => {
        mod $name {
            type T = $t;
            #[inline(never)] pub fn nine(a: &[T], w: usize, h: usize, k: &[T; 9], o: &mut [T]) { for y in 1..h.max(1) - 1 { for x in 1..w.max(1) - 1 { let mut s = 0 as T; for dy in 0..3 { for dx in 0..3 { s = $add(s, $mul(a[(y + dy - 1) * w + x + dx - 1], k[dy * 3 + dx])); } } o[y * w + x] = s; } } }
            #[inline(never)] pub fn five(a: &[T], w: usize, h: usize, o: &mut [T]) { for y in 1..h.max(1) - 1 { for x in 1..w.max(1) - 1 { let i = y * w + x; o[i] = $add($add(a[i - 1], a[i + 1]), $add(a[i - w], $add(a[i + w], a[i]))); } } }
            #[inline(never)] pub fn within(a: &mut [T], from: usize, by: usize, n: usize) { for i in 0..n { a[from + i] = $add(a[from + i], a[from + i + by]); } }
            #[inline(never)] pub fn behind(a: &mut [T], from: usize, by: usize, n: usize) { for i in 0..n { a[from + i] = $add(a[from + i], a[from.wrapping_add(i).wrapping_sub(by)]); } }
            #[inline(never)] pub fn around(a: &[T], o: &mut [T], turn: usize) { for i in 0..o.len() { let j = i.wrapping_add(turn); o[i] = if j < a.len() { $add(a[j], 1 as T) } else { 7 as T }; } }
            #[inline(never)] pub fn down(a: &[T], o: &mut [T], from: usize, k: T) { let n = o.len(); for i in 0..n { o[i] = $mul(a[from - i], k); } }
            #[inline(never)] pub fn down_too(a: &[T], o: &mut [T], from: usize) { let mut i = o.len(); while i > 0 { i -= 1; o[i] = if i >= from { $add(a[i - from], 2 as T) } else { a[i] }; } }
            #[inline(never)] pub fn near(a: &[T], o: &mut [T], r: usize) { for i in 0..o.len() { let left = if i >= r { a[i - r] } else { 0 as T }; let right = if i + r < a.len() { a[i + r] } else { 1 as T }; o[i] = $add($mul(left, 3 as T), right); } }
            #[inline(never)] pub fn signed(a: &[T], o: &mut [T], r: i64) { for i in 0..o.len() as i64 { let j = i - r; o[i as usize] = if j >= 0 && j < a.len() as i64 { a[j as usize] } else if j < -40 { 5 as T } else { 6 as T }; } }
            #[inline(never)] pub fn but(a: &[T], o: &mut [T], one: usize) { for i in 0..o.len() { o[i] = if i == one { 9 as T } else { $add(a[i], a[one]) }; } }
            #[inline(never)] pub fn left(a: &[T], o: &mut [T], from: usize, by: usize) { for i in 0..o.len() { let left = from.wrapping_sub(i); o[i] = if left < by { $add(a[i], 1 as T) } else if left > 1 << 40 { 3 as T } else { a[i] }; } }
            #[inline(never)] pub fn some(a: &[T], o: &mut [T], which: usize) { for i in 0..o.len() { let mut s = a[i]; for d in 1..5 { if which >> d & 1 != 0 { if i + d < a.len() { s = $add(s, a[i + d]); } } else if i >= d { s = $mul(s, a[i - d]); } } o[i] = s; } }
            #[inline(never)] pub fn rules(a: &[T], w: usize, h: usize, o: &mut [T], x3: T, x2: T) { for y in 1..h.max(1) - 1 { for x in 1..w.max(1) - 1 { let i = y * w + x; let n = $add($add(a[i - 1], a[i + 1]), $add(a[i - w], a[i + w])); o[i] = if n == x3 || (n == x2 && a[i] == 1 as T) { 1 as T } else { 0 as T }; } } }
            #[inline(never)] pub fn rules_too(a: &[T], w: usize, h: usize, o: &mut [u8], x3: T, x2: T) { for y in 1..h.max(1) - 1 { for x in 1..w.max(1) - 1 { let i = y * w + x; let n = $add($add(a[i - 1], a[i + 1]), $add(a[i - w], a[i + w])); o[i] = (n == x3 || (n == x2 && a[i] != 1 as T)) as u8; } } }
            #[inline(never)] pub fn floors(o: &mut [T], n: usize, x: T) { for k in 0..n { for i in 0..n { for j in 0..n { let t = $add(x, o[k * n + j]); if t < o[i * n + j] { o[i * n + j] = t; } } } } }
            #[inline(never)] pub fn grows(a: &[T], o: &mut [T], from: usize, x: T) { for i in 0..o.len() { let t = $add(a[from + i], x); if t < o[i] { o[i] = t; } } }
            #[inline(never)] pub fn three(a: &[T], o: &mut [T], from: usize, x: T) { for i in 0..o.len() { let t = a[from + i]; if t < x { o[i] = $add(o[i], t); } else if t == x { o[i] = 5 as T; } else if o[i] > t { o[i] = $mul(t, 2 as T); } } }
            #[inline(never)] pub fn own(a: &[T], o: &mut [T], one: usize, w: usize) { for i in 0..a.len() { if i + w > 40 { o[i] = $add(a[i], o[one]); } else { o[i] = $add($mul(a[i], o[one]), 1 as T); } } }
            #[inline(never)] pub fn up_to(a: &[T], o: &mut [T], last: usize) { for i in 0..o.len() { o[i] = if i > last { $add($mul($add($mul(a[i], 3 as T), 1 as T), a[i]), 5 as T) } else { $add(a[i], 1 as T) }; } }
            #[inline(never)] pub fn turned(a: &[T], o: &mut [T], from: usize) { let mut last = 9 as T; for i in 0..o.len() { o[i] = $add(a[i], last); last = if i < from { 3 as T } else { 4 as T }; } }
            #[inline(never)] pub fn turned_too(a: &[T], o: &mut [T], from: usize) { let mut last = 9 as T; for i in 0..o.len() { o[i] = $add(a[i], last); if i >= from { last = 3 as T; } else { last = $add(last, a[i]); } } }
            #[inline(never)] pub fn known(a: &[T], o: &mut [T], from: usize, by: usize) { for i in 0..o.len() { let mut s = a[i]; for d in 1..4 { if from > d * by { s = $add(s, $mul(a[i], d as T)); } else { s = $add(s, 1 as T); } } o[i] = if i < from { s } else { 0 as T }; } }
            #[inline(never)] pub fn least(a: &[T], o: &mut [T], w: usize) { for i in 1..w.max(1) - 1 { let (l, m, r) = (a[i - 1], a[i], a[i + 1]); let mut b = l; if m < b { b = m; } if r < b { b = r; } o[i] = $add(b, a[w + i]); } }
        }
    };
}

ranges!(f32s, f32, |a: f32, b: f32| a + b, |a: f32, b: f32| a * b);
ranges!(f64s, f64, |a: f64, b: f64| a + b, |a: f64, b: f64| a * b);
ranges!(i32s, i32, |a: i32, b: i32| a.wrapping_add(b), |a: i32, b: i32| a.wrapping_mul(b));
ranges!(u8s, u8, |a: u8, b: u8| a.wrapping_add(b), |a: u8, b: u8| a.wrapping_mul(b));
ranges!(u64s, u64, |a: u64, b: u64| a.wrapping_add(b), |a: u64, b: u64| a.wrapping_mul(b));

fn main() {
    let case: u64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let r = |k: u64| mix(case / 26 * 1000 + k);
    let w = [0, 1, 3, 9, 31, 64, 200, 1500][(r(1) % 8) as usize] + (r(2) % 9) as usize;
    let h = 1 + (r(3) % 9) as usize;
    // One place too few now and then, so that the last turn panics.
    let len = (w * h).saturating_sub((r(4) % 3 / 2) as usize);
    let some = |n: u64| [0, 1, 2, (n % 90) as usize, w, len, len / 2, 0usize.wrapping_sub((n % 60) as usize)][(n >> 32) as usize % 8];
    macro_rules! run {
        ($m:ident, $t:ty) => {{
            let a: Vec<$t> = (0..len as u64).map(|i| (mix(i ^ case) % if case % 26 == 17 { 3 } else { 100 }) as $t).collect();
            let mut o: Vec<$t> = a.iter().map(|&x| x + 1 as $t).collect();
            let k: [$t; 9] = std::array::from_fn(|i| (i % 3) as $t);
            let (p, q) = (some(r(5)), some(r(6)));
            let told = |o: &[$t]| o.iter().fold(0u64, |h, &x| mix(h ^ (x as f64).to_bits()));
            match case % 26 {
                0 => $m::nine(&a, w, h, &k, &mut o),
                1 => $m::five(&a, w, h, &mut o),
                2 => $m::within(&mut o, (p % 200).min(len), q % 100, len.saturating_sub(p % 200 + q % 100)),
                3 => $m::behind(&mut o, (q % 100).min(len), q % 100, len.saturating_sub(q % 100)),
                4 => $m::around(&a, &mut o, p),
                5 => $m::down(&a, &mut o, len.wrapping_sub(1 + (r(7) % 9 / 8) as usize), 3 as $t),
                6 => $m::down_too(&a, &mut o, p),
                7 => $m::near(&a, &mut o, p),
                8 => $m::signed(&a, &mut o, p as i64),
                9 => $m::but(&a, &mut o, p % len.max(1)),
                10 => $m::but(&a, &mut o, p),
                11 => $m::within(&mut o, p, q, len),
                12 => $m::nine(&a, w + 1, h, &k, &mut o),
                13 => $m::five(&a, w, h + 1, &mut o),
                14 => { let n = o.len() / 2; let (x, y) = o.split_at_mut(n); $m::near(x, y, q % 70); $m::around(y, x, 1) }
                15 => $m::left(&a, &mut o, q % (len + 90), p % 70),
                16 => $m::some(&a, &mut o, (r(8) % 32) as usize),
                17 => { let mut b = vec![7u8; len]; $m::rules_too(&a, w, h, &mut b, 5 as $t, 4 as $t); print!("{:?} ", b.iter().fold(0u64, |h, &x| mix(h ^ x as u64))); $m::rules(&a, w, h, &mut o, 6 as $t, 4 as $t) }
                18 => { $m::grows(&a, &mut o[..len / 2], p % (len + 1) / 2, 3 as $t); $m::floors(&mut o, (len as f64).sqrt().min(40.0) as usize, 20 as $t) }
                19 => $m::three(&a, &mut o[..len / 2], q % (len + 1) / 2, 50 as $t),
                20 => $m::least(&a, &mut o, w),
                21 => if len > 0 { $m::own(&a, &mut o, q % len, p % 50) },
                22 => $m::up_to(&a, &mut o, p),
                23 => { $m::turned(&a, &mut o, p); let n = o.len() / 2; $m::turned_too(&a, &mut o[n..], 1 + q % 40 * 8) }
                24 => $m::known(&a, &mut o, p, q % 90),
                _ => $m::behind(&mut o, p, q, len),
            }
            println!("{} {:?}", told(&o), &o[..o.len().min(4)]);
        }};
    }
    match black_box(r(9) % 5) { 0 => run!(f32s, f32), 1 => run!(f64s, f64), 2 => run!(i32s, i32), 3 => run!(u8s, u8), _ => run!(u64s, u64) }
}
