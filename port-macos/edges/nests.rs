// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! Loops around loops that add up floats in order, of which the outer turns may go side by side: with places that end
//! before the loops do, that are stored to and loaded, with counters near the largest number, and with loops of no turn.

use std::cell::Cell;
use std::hint::black_box;

fn mix(mut x: u64) -> u64 {
    x = x.wrapping_add(0x9e3779b97f4a7c15);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

macro_rules! nests {
    ($name:ident, $t:ty, $i:ty) => {
        mod $name {
            use std::cell::Cell;
            type T = $t;
            #[inline(never)] pub fn product(o: &mut [T], a: &[T], b: &[T], n: usize, m: usize, l: usize) { for i in 0..n { for j in 0..m { let mut s = 0.5; for k in 0..l { s += a[i * l + k] * b[k * m + j]; } o[i * m + j] = s; } } }
            #[inline(never)] pub fn into_place(o: &[Cell<T>], a: &[Cell<T>], b: &[Cell<T>], n: usize, m: usize, l: usize) { for i in 0..n { for j in 0..m { for k in 0..l { o[i * m + j].set(o[i * m + j].get() + a[i * l + k].get() * b[k * m + j].get()); } } } }
            #[inline(never)] pub fn shared(o: &[Cell<T>], a: &[Cell<T>], n: usize, m: usize) { for i in 0..n { let mut s = o[i].get(); for j in 0..m { s += a[i + j].get(); } o[i].set(s); } }
            #[inline(never)] pub fn rows(o: &mut [T], a: &[T], x: &[T], n: usize) -> usize { let mut last = 0; let mut i = 0; while i < n { let mut s = 1.0; for j in 0..x.len() { s -= a[i * x.len() + j] * x[j]; } o[i] = s; last = i * 3 + 1; i += 1; } last + i }
            #[inline(never)] pub fn columns(o: &mut [T], a: &[T], x: &[T], by: usize) { for j in 0..o.len() { let mut s = 0.0; for i in 0..x.len() { s += a[i * by + j] / x[i]; } o[j] = s.sqrt(); } }
            #[inline(never)] pub fn slides(o: &mut [T], a: &[T], k: &[T], from: usize) { for i in 0..o.len() { let mut s = 0.0; for j in 0..k.len() { s = s * 0.5 + a[from + i + j] * k[k.len() - 1 - j]; } o[i] = -s; } }
            #[inline(never)] pub fn back(o: &mut [T], a: &[T], k: &[T], from: usize) { for i in 0..o.len() { let mut s = 0.0; for j in 0..k.len() { s += a[from + i - j] * k[j]; } o[i] = s; } }
            #[inline(never)] pub fn square(o: &mut [T], w: usize, a: &[T], k: &[T], r: usize) { for x in 0..o.len() { let mut s = 0.0; for dy in 0..r { for dx in 0..r { s += a[dy * w + x + dx] * k[dy * r + dx]; } } o[x] = s; } }
            #[inline(never)] pub fn numbers(o: &mut [T], v: &[T], from: usize) { for i in 0..o.len() { let mut s = 0.0; for j in 0..v.len() { let k = from + i + j; s += v[j] / ((k * (k + 1) / 2 + i + 1) as T); } o[i] = s; } }
            #[inline(never)] pub fn counts(o: &mut [T], v: &[T], by: $i) { for i in 0..o.len() { let mut s = 0.0; for j in 0..v.len() { s += v[j] * ((i as $i).wrapping_mul(by) ^ j as $i) as T; } o[i] = s; } }
            #[inline(never)] pub fn two(o: &mut [T], p: &mut [T], x: &[T], c: &[T], n: usize) { for k in 0..n { let (mut a, mut b) = (0.0, 0.0); for t in 0..x.len() { a += x[t] * c[t * n + k]; b -= x[t] * c[t * n + n - 1 - k]; } o[k] = a; p[k] = b; } }
            #[inline(never)] pub fn pairs(o: &mut [[T; 2]], x: &[[T; 2]], c: &[T]) { for i in 0..o.len() { let (mut a, mut b) = (0.0, 1.0); for t in 0..c.len() { a += x[i + t][0] * c[t]; b += x[i + t][1] * c[t]; } o[i][0] = a; o[i][1] = b; } }
            #[inline(never)] pub fn half(o: &mut [[T; 2]], x: &[[T; 2]], c: &[T]) { for i in 0..o.len() { let mut a = o[i][1]; for t in 0..c.len() { a += x[i][0] * c[t]; } o[i][0] = a; } }
            #[inline(never)] pub fn bent(o: &mut [T], w: &[T], x: &[T], b: &[T]) { for i in 0..o.len() { let mut s = b[i]; for j in 0..x.len() { s += w[i * x.len() + j] * x[j]; } o[i] = if s > 10.0 { s } else { 0.0 }; } }
            #[inline(never)] pub fn twice(o: &mut [T], a: &[T], n: usize) { for i in 0..o.len() { let mut s = 0.0; for j in 0..n { s += a[j * 2 + i]; } let mut t = 1.0; for j in 0..n + 1 { t *= a[i + j] * 0.25; } o[i] = s - t; } }
            #[inline(never)] pub fn down(o: &mut [T], a: &[T], c: &[T]) { for i in 0..o.len() { let mut s = 0.0; let mut k = c.len(); while k > 0 { k -= 1; s = s * a[i] + c[k]; } o[i] = s; } }
            #[inline(never)] pub fn stops(o: &mut [T], a: &[T], m: usize, most: T) -> usize { for i in 0..o.len() { let mut s = 0.0; for j in 0..m { s += a[i + j]; if s > most { return i * 1000 + j; } } o[i] = s; } 7 }
            #[inline(never)] pub fn corner(o: &mut [T], a: &[T]) { for i in 0..o.len() { let mut s = 0.0; for j in 0..i { s += a[i + j]; } o[i] = s; } }
            #[inline(never)] pub fn lists(o: &mut [T], a: &[Vec<T>], x: &[T]) { for i in 0..o.len() { let mut s = 0.0; for j in 0..x.len() { s += a[j][i] * x[j]; } o[i] = s; } }
            #[inline(never)] pub fn some(o: &mut [T], a: &[T], x: &[T], by: usize) { for i in 0..o.len() { let mut s = 0.0; for j in 0..x.len() { s += a[i * by] * x[j]; } o[i] = s; } }
            #[inline(never)] pub fn choice(o: &mut [T], a: &[T], x: &[T], least: usize) { for i in 0..o.len() { let mut s = 0.0; for j in 0..x.len() { s += if i + j < least { a[i] } else { x[j] }; } o[i] = s; } }
            #[inline(never)] pub fn apart(o: &mut [T], a: &[T], x: &[T], by: usize) { for i in 0..o.len() / by.max(1) { let mut s = 0.0; for j in 0..x.len() { s += a[i + j] * x[j]; } o[i * by] = s; } }
            #[inline(never)] pub fn grid(o: &mut [Vec<T>], a: &[Vec<T>], b: &[Vec<T>], m: usize, n: usize) { for i in 0..m { for j in 0..n { let mut s = 0.0; for k in 0..b.len() { s += a[i][k] * b[k][j]; } o[i][j] = s; } } }
            #[inline(never)] pub fn zipped(o: &mut [T], a: &[T], b: &[T], n: usize) { for (i, row) in o.chunks_exact_mut(n).enumerate() { for (j, o) in row.iter_mut().enumerate() { *o = a[i * n..(i + 1) * n].iter().enumerate().map(|(k, x)| x * b[k * n + j]).sum(); } } }
            #[inline(never)] pub fn both(o: &mut [T], a: &[T], x: &[T]) { for (o, row) in o.iter_mut().zip(a.chunks(x.len().max(1))) { *o = row.iter().zip(x).map(|(a, x)| (a - x) * (a - x)).sum::<T>().sqrt(); } }
            #[inline(never)] pub fn deep(o: &mut [T], a: &[Vec<Vec<T>>], n: usize) { for i in 0..n { let mut s = 0.0; for p in a { for r in p { s = s * 0.75 + r[i]; } } o[i] = s; } }
            #[inline(never)] pub fn steps(o: &mut [T], a: &[T], m: usize) { let mut i = 0; while i < o.len() { let mut s = 0.0; let mut j = 0; while j < m { s += a[i + j]; j += 4; } o[i] = s; i += 2; } }
            #[inline(never)] pub fn escape(w: usize, h: usize, most: u32) -> u64 { let mut n = 0u64; for y in 0..h { for x in 0..w { let (cr, ci) = (x as T * 3.0 / w as T - 2.0, y as T * 2.0 / h as T - 1.0); let (mut r, mut i, mut k) = (0.0, 0.0, 0); while k < 40 && k < most && r * r + i * i < 4.0 { let t = r * r - i * i + cr; i = 2.0 * r * i + ci; r = t; k += 1; } n += k as u64; } } n }
            #[inline(never)] pub fn picture(o: &mut [u8], w: usize, a: &[T]) { for x in 0..w { let c = a[x] * 0.2; let mut r = 0.0; let mut n = 7u8; for k in 0..100u8 { if r > 9.0 { n = k; break; } if r < -8.0 { n = k + 100; break; } r = r * r + c; } o[x] = n; } }
            #[inline(never)] pub fn roots(o: &mut [T], a: &[T], most: u32) { for i in 0..o.len() { let mut x = a[i]; let mut k = 0; loop { let y = (x + a[i] / x) * 0.5; k += 1; if (y - x).abs() < 1e-3 || k > most { x = y; break; } x = y; } o[i] = x; } }
            #[inline(never)] pub fn series(o: &mut [T], a: &[T], n: usize) -> u32 { let mut all = 0u32; for i in 0..n { let x = a[i]; let (mut s, mut t, mut k) = (1.0, 1.0, 1.0); let mut turns = 0; while t > 1e-4 { t = t * x / k; s += t; k += 1.0; turns += 3; if turns > 90 { break; } } o[i] = s - k; all += turns; } all }
            #[inline(never)] pub fn sums(a: &[T], x: &[T], n: usize) -> (usize, u32) { let (mut p, mut q) = (3, 4_294_967_000u32); for i in 0..n { let mut s = 0.0; for j in 0..x.len() { s += a[i + j] * x[j]; } let big = s > 1.0; p += if big { 2 } else { 1 }; q += i as u32; } (p, q) }
            #[inline(never)] pub fn samples(o: &mut [T], n: usize, m: usize, c: &[T]) { for x in 0..n { let mut all = 0.0; for s in 0..m { let mut r = c[s] + x as T * 0.125; let mut k = 0; while r < 50.0 && k < 30 { r = r * 1.5 + c[s]; k += 1; } all += r * k as T; } o[x] = all; } }
            #[inline(never)] pub fn parts(o: &mut [T], a: &[T], most: u32) -> u32 { let mut all = 0u32; for i in 0..o.len() { let c = a[i]; let (mut x, mut j) = (0.5, 0u32); while x < c && j < most { x = x * 1.25 + 0.5; j += 1; } let (mut y, mut k) = (c * 0.25, 0u32); while y > 0.75 && k < most { y = y * 0.5; k += 1; } o[i] = x - y; all = all.wrapping_mul(3).wrapping_add(j * 100 + k); } all }
            #[inline(never)] pub fn wraps(o: &mut [T], a: &[T], x: &[T], by: usize) { for i in 0..o.len() { let mut s = 0.0; for j in 0..x.len() { s += a[i.wrapping_mul(by).wrapping_add(j)] * x[j]; } o[i] = s; } }
            #[inline(never)] pub fn mixed(o: &[Cell<T>], a: &[&[Cell<T>]], x: &[T]) { for i in 0..o.len() { let mut s = 0.0; for k in 0..x.len() { s += a[k][i].get() * x[k]; } o[i].set(s * 0.125); } }
            #[inline(never)] pub fn whole(o: &mut [$i], a: &[u8], b: &[$i], m: usize, l: usize) { for i in 0..m { for j in 0..o.len() / m { let mut s = 5; for k in 0..l { s = (s as $i).wrapping_mul(33) ^ (a[i * l + k] as $i).wrapping_mul(7).wrapping_sub(b[k + j]); } o[i * (o.len() / m) + j] = s; } } }
            #[inline(never)] pub fn fours(o: &mut [T], a: &[T], x: &[T]) { for i in 0..o.len() / 4 { let mut s = 0.0; for j in 0..x.len() { s += a[i * 4 + 1] * x[j]; } o[i * 4 + 2] = s; } }
        }
    };
}

nests!(f32s, f32, i32);
nests!(f64s, f64, i64);

fn main() {
    let case: u64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let r = |k: u64| mix(case / 43 * 1000 + k);
    let few = |k: u64| [0, 1, 2, 3, 5, 8, 13, 20][(r(k) % 8) as usize];
    let n = [0, 1, 3, 4, 7, 8, 9, 15, 16, 17, 31, 32, 33, 40, 64, 70][(r(1) % 16) as usize];
    let (m, l) = (few(2), few(3));
    // Now and then a place too few, so that some turn panics.
    let less = |k: u64| if r(k) % 5 == 0 { 1 + (r(k) >> 8) as usize % 3 } else { 0 };
    macro_rules! run {
        ($m:ident, $t:ty, $i:ty) => {{
            let some = |len: usize, k: u64| -> Vec<$t> { (0..len.saturating_sub(less(k)) as u64).map(|i| (mix(i ^ k << 32 ^ case) % 1000) as $t / 64.0 - 3.0).collect() };
            let told = |o: &[$t]| { println!("{} {:?}", o.iter().fold(0u64, |h, &x| mix(h ^ if x.is_nan() { 1 } else { (x as f64).to_bits() })), &o[..o.len().min(4)]); };
            let mut o = some(n + less(9), 50);
            match case % 43 {
                0 => { let mut o = some(m * n, 10); $m::product(&mut o, &some(m * l, 11), &some(l * n, 12), m, n, l); told(&o) }
                1 | 2 => {
                    // All three lie in one, and may share some.
                    let cells: Vec<Cell<$t>> = some(m * n + m * l + l * n + 40, 13).into_iter().map(Cell::new).collect();
                    let len = cells.len();
                    let at = |k: u64, of: usize| { let from = (r(k) as usize % (len + 1)).min(len.saturating_sub(of)); &cells[from..] };
                    let (x, y, z) = if case % 43 == 1 { (&cells[..m * n], &cells[(m * n).min(len)..], &cells[(m * n + m * l).min(len)..]) } else { (at(14, m * n), at(15, m * l), at(16, l * n)) };
                    $m::into_place(x, y, z, m, n, l);
                    told(&cells.iter().map(|x| x.get()).collect::<Vec<$t>>())
                }
                3 | 4 => {
                    let cells: Vec<Cell<$t>> = some(n * 2 + m + 90, 17).into_iter().map(Cell::new).collect();
                    let len = cells.len();
                    let from = if case % 43 == 3 { r(18) as usize % 80 } else { n };
                    let by = r(19) as usize % 80;
                    $m::shared(&cells[from.min(len)..], &cells[by.min(len)..], n, m);
                    told(&cells.iter().map(|x| x.get()).collect::<Vec<$t>>())
                }
                5 => { println!("{}", $m::rows(&mut o, &some(n * l, 20), &some(l, 21), n)); told(&o) }
                6 => { let by = n + few(22); $m::columns(&mut o, &some(by * l, 23), &some(l, 24), by); told(&o) }
                7 => { $m::slides(&mut o, &some(n + l + 9, 25), &some(l, 26), few(27)); told(&o) }
                8 => { $m::back(&mut o, &some(n + 30, 28), &some(l, 29), few(30) + few(31)); told(&o) }
                9 => { let w = n + l; $m::square(&mut o, w, &some(w * l, 32), &some(l * l, 33), l); told(&o) }
                10 => { let from = [0, 7, 1 << 15, 1 << 16, (1 << 31) - 20, 1 << 31, (1 << 32) - 9, usize::MAX - 30][(r(34) % 8) as usize]; $m::numbers(&mut o, &some(l, 35), from); told(&o) }
                11 => { $m::counts(&mut o, &some(l, 36), r(37) as $i); told(&o) }
                12 => { let mut p = some(n, 38); $m::two(&mut o, &mut p, &some(l, 39), &some(l * n, 40), n); told(&o); told(&p) }
                13 | 14 => {
                    let both = |len: usize, k: u64| -> Vec<[$t; 2]> { some(len * 2 + 1, k).chunks_exact(2).map(|c| [c[0], c[1]]).collect() };
                    let mut o = both(n, 41);
                    if case % 43 == 13 { $m::pairs(&mut o, &both(n + l, 42), &some(l, 43)) } else { $m::half(&mut o, &both(n, 42), &some(l, 43)) }
                    told(&o.concat())
                }
                15 => { $m::bent(&mut o, &some(n * l, 44), &some(l, 45), &some(n, 46)); told(&o) }
                16 => { $m::twice(&mut o, &some(n + 2 * l + 2, 47), l); told(&o) }
                17 => { $m::down(&mut o, &some(n, 48), &some(l, 49)); told(&o) }
                18 => { println!("{}", $m::stops(&mut o, &some(n + l, 51), l, (r(52) % 200) as $t)); told(&o) }
                19 => { $m::corner(&mut o, &some(2 * n, 53)); told(&o) }
                20 => { let a: Vec<Vec<$t>> = (0..l as u64).map(|k| some(n + 1, 54 + k)).collect(); $m::lists(&mut o, &a, &some(l, 80)); told(&o) }
                21 => { let by = [0, 1, 2, 5, n][(r(81) % 5) as usize]; $m::some(&mut o, &some(n * by + 1, 82), &some(l, 83), by); told(&o) }
                22 => { $m::choice(&mut o, &some(n, 84), &some(l, 85), r(86) as usize % 60); told(&o) }
                23 => { $m::apart(&mut o, &some(n + l, 87), &some(l, 88), few(89)); told(&o) }
                24 => { $m::fours(&mut o, &some(n, 90), &some(l, 91)); told(&o) }
                25 => { let rows = |c: usize, w: usize, k: u64| -> Vec<Vec<$t>> { (0..c as u64).map(|q| some(w + (r(k + q) % 9 / 8) as usize, k + q)).collect() }; let mut o = rows(m, n, 100); $m::grid(&mut o, &rows(m, l, 130), &rows(l, n, 160), m, n); told(&o.concat()) }
                26 => { let mut o = some(n * n, 92); let mut a = some(n * n, 93); a.resize(n * n, 1.0); $m::zipped(&mut o, &a, &some(n * n, 94), n.max(1)); told(&o) }
                27 => { $m::both(&mut o, &some(n * l, 95), &some(l, 96)); told(&o) }
                28 => { let a: Vec<Vec<Vec<$t>>> = (0..m as u64).map(|p| (0..r(200 + p) % 4).map(|q| some(n + 1, 210 + p * 4 + q)).collect()).collect(); $m::deep(&mut o, &a, n); told(&o) }
                29 => { $m::steps(&mut o, &some(n + 20, 97), l); told(&o) }
                30 => { println!("{}", $m::escape(n, m, [0, 1, 7, 39, 40, 41, 90][(r(98) % 7) as usize])); told(&o) }
                31 => { let mut o = vec![9u8; n]; $m::picture(&mut o, n, &some(n, 99)); println!("{:?}", o) }
                32 => { $m::roots(&mut o, &some(n, 240), [0, 1, 5, 60][(r(241) % 4) as usize]); told(&o) }
                33 => { let a: Vec<$t> = some(n, 242).iter().map(|x| *x * [0.1, 0.5, 1.0][(r(243) % 3) as usize]).collect(); println!("{}", $m::series(&mut o, &a, n)); told(&o) }
                34 => println!("{:?}", $m::sums(&some(n + l, 244), &some(l, 245), n)),
                35 => { $m::samples(&mut o, n, m, &some(m, 246)); told(&o) }
                36 => { let by = [1, 2, usize::MAX, 1 << 63, 1 << 62, (1 << 63) + 1, 0usize.wrapping_sub(4)][(r(247) % 7) as usize]; $m::wraps(&mut o, &some(n * 2 + l, 248), &some(l, 249), by); told(&o) }
                37 => {
                    let cells: Vec<Cell<$t>> = some(n * 4 + 60, 250).into_iter().map(Cell::new).collect();
                    let from = |k: u64| (if r(k) % 4 == 0 { r(k + 1) as usize % 60 } else { n + n * (r(k) >> 9) as usize % (2 * n + 1) }).min(cells.len());
                    let rows: Vec<&[Cell<$t>]> = (0..l as u64).map(|k| &cells[from(260 + k * 2)..]).collect();
                    let at = r(251) as usize % 60;
                    $m::mixed(&cells[at..(at + n).min(cells.len()).max(at)], &rows, &some(l, 252));
                    told(&cells.iter().map(|x| x.get()).collect::<Vec<$t>>())
                }
                38 => { let m = m.max(1); let mut o = vec![0 as $i; m * n]; let a: Vec<u8> = some(m * l, 270).iter().map(|x| *x as u8).collect(); let b: Vec<$i> = some(n + l, 271).iter().map(|x| *x as $i * 9_999_999).collect(); $m::whole(&mut o, &a, &b, m, l); println!("{:?}", o.iter().fold(0u64, |h, &x| mix(h ^ x as u64))) }
                39 => { println!("{}", $m::parts(&mut o, &some(n, 272), [0, 1, 5, 60][(r(273) % 4) as usize])); told(&o) }
                // Whole lists of pages, where the last place ends one.
                40 => { let mut o = some(3000, 92); $m::slides(&mut o, &some(3000 + l, 93), &some(l + 1, 94), 0); told(&o) }
                41 => { let mut o = some(60 * 61, 95); $m::product(&mut o, &some(60 * 59, 96), &some(59 * 61, 97), 60, 61, 59); told(&o) }
                _ => { let x: Vec<$t> = some(l, 98).iter().map(|x| if *x > 0.0 { *x * <$t>::MAX } else { *x }).collect(); $m::rows(&mut o, &some(n * l, 99), &x, n); told(&o) }
            }
        }};
    }
    if black_box(r(0) % 2) == 0 { run!(f32s, f32, i32) } else { run!(f64s, f64, i64) }
}
