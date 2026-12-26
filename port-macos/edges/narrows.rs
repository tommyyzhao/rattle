// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! Loops around loops whose turns store fewer bytes than the lanes that hold what they store, so that the smallest block
//! of turns has to fill a word of what is stored.

use std::cell::Cell;
use std::hint::black_box;

macro_rules! narrows {
    ($name:ident, $f:ty, $t:ty) => {
        mod $name {
            use std::cell::Cell;
            type F = $f;
            type T = $t;
            #[inline(never)] pub fn shifted(o: &mut [T], q: &[F], c: &[T], n: usize) { for i in 0..n { let mut y = (q[i] as T) >> 7; for t in 0..c.len() { y ^= c[t]; } o[i] = y; } }
            #[inline(never)] pub fn masked(o: &mut [T], q: &[F], c: &[T], n: usize) { for i in 0..n { let mut y = (q[i] as T) & 0x5b; for t in 0..c.len() { y = y.wrapping_mul(3) ^ c[t]; } o[i] = y; } }
            #[inline(never)] pub fn divided(o: &mut [T], q: &[F], c: &[T], n: usize) { for i in 0..n { let mut y = (q[i] as T) / 3; for t in 0..c.len() { y = y.wrapping_add(c[t]); } o[i] = y; } }
            #[inline(never)] pub fn cut(o: &mut [T], q: &[F], c: &[F], n: usize) { for i in 0..n { let mut y = q[i] >> 1; for t in 0..c.len() { y = (y ^ c[t]).wrapping_add(c[t] >> 3); } o[i] = (y >> 2) as T; } }
            #[inline(never)] pub fn both(o: &mut [T], p: &mut [F], q: &[F], c: &[T], n: usize) { for i in 0..n { let mut y = q[i] >> 5; for t in 0..c.len() { y = y.wrapping_sub(c[t] as F); } o[i] = y as T; p[i] = y; } }
            #[inline(never)] pub fn kept(o: &[Cell<T>], q: &[F], c: &[T], n: usize) { for i in 0..n { for t in 0..c.len() { o[i].set(o[i].get() ^ (q[i] >> 2) as T ^ c[t]); } } }
            #[inline(never)] pub fn last(o: &mut [T], q: &[F], c: &[T], n: usize) -> F { let mut z = 9; for i in 0..n { let mut y = q[i] >> 3; for t in 0..c.len() { y ^= c[t] as F; } o[i] = y as T; z = y; } z }
            #[inline(never)] pub fn floats(o: &mut [T], q: &[f64], c: &[f64], n: usize) { for i in 0..n { let mut s = q[i]; for t in 0..c.len() { s += c[t]; } o[i] = if s > 40.0 { 3 } else { 5 }; } }
            #[inline(never)] pub fn counts(o: &mut [T], c: &[F], n: usize) { for i in 0..n { let mut y = i as F; for t in 0..c.len() { y = y.wrapping_mul(5) ^ c[t]; } o[i] = y as T; } }
        }
    };
}
narrows!(from8to8, u8, u8);
narrows!(from16to8, u16, u8);
narrows!(from32to8, u32, u8);
narrows!(from64to8, u64, u8);
narrows!(from32to16, u32, u16);
narrows!(from64to16, u64, u16);
narrows!(from64to32, u64, u32);
narrows!(signed64to8, i64, i8);
narrows!(signed32to16, i32, i16);
narrows!(mixed64to8, i64, u8);

macro_rules! run {
    ($name:ident, $f:ty, $t:ty, $n:expr, $m:expr) => {{
        let (n, m) = ($n, $m);
        let q: Vec<$f> = (0..n + 2).map(|i| ((i as u64).wrapping_mul(0x9e3779b97f4a7c15) >> 3) as $f).collect();
        let (c, d): (Vec<$t>, Vec<$f>) = ((0..m).map(|i| (i * 77 + 41) as $t).collect(), (0..m).map(|i| ((i as u64).wrapping_mul(0xbf58476d1ce4e5b9) >> 5) as $f).collect());
        let (x, y): (Vec<f64>, Vec<f64>) = ((0..n + 2).map(|i| (i * 37 % 64) as f64).collect(), (0..m).map(|i| i as f64).collect());
        // What isn't stored to stays as it was, and shows.
        let fresh = || black_box(vec![99 as $t; n + 2]);
        let (q, c, d, x, y, n) = (black_box(&q[..]), black_box(&c[..]), black_box(&d[..]), black_box(&x[..]), black_box(&y[..]), black_box(n));
        let mut o = fresh(); $name::shifted(&mut o, q, c, n); println!("shifted {o:?}");
        let mut o = fresh(); $name::masked(&mut o, q, c, n); println!("masked {o:?}");
        let mut o = fresh(); $name::divided(&mut o, q, c, n); println!("divided {o:?}");
        let mut o = fresh(); $name::cut(&mut o, q, d, n); println!("cut {o:?}");
        let (mut o, mut p) = (fresh(), vec![98 as $f; n + 2]); $name::both(&mut o, &mut p, q, c, n); println!("both {o:?} {p:?}");
        let o: Vec<Cell<$t>> = fresh().into_iter().map(Cell::new).collect(); $name::kept(&o, q, c, n); let o: Vec<$t> = o.iter().map(|x| x.get()).collect(); println!("kept {o:?}");
        let mut o = fresh(); let z = $name::last(&mut o, q, c, n); println!("last {o:?} {z}");
        let mut o = fresh(); $name::floats(&mut o, x, y, n); println!("floats {o:?}");
        let mut o = fresh(); $name::counts(&mut o, d, n); println!("counts {o:?}");
    }};
}

fn main() {
    let case: usize = std::env::args().nth(1).unwrap().parse().unwrap();
    let (n, m) = (case / 10 % 40, [1, 3, 0, 8][case / 400]);
    match case % 10 {
        0 => run!(from8to8, u8, u8, n, m),
        1 => run!(from16to8, u16, u8, n, m),
        2 => run!(from32to8, u32, u8, n, m),
        3 => run!(from64to8, u64, u8, n, m),
        4 => run!(from32to16, u32, u16, n, m),
        5 => run!(from64to16, u64, u16, n, m),
        6 => run!(from64to32, u64, u32, n, m),
        7 => run!(signed64to8, i64, i8, n, m),
        8 => run!(signed32to16, i32, i16, n, m),
        _ => run!(mixed64to8, i64, u8, n, m),
    }
}
