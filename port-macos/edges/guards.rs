// SPDX-License-Identifier: Apache-2.0
// Loops that ask the same in each turn: whether a row is there, whether a divisor or a step is 0, whether a sum wraps.
// The compiler asks once, before a copy of the loop. The answers differ here by the case, some loops leave before they
// would have asked, and others stop in some later turn. The argument picks a loop and the numbers.
use std::hint::black_box as bb;

type Rows = Vec<Vec<u8>>;

/// Neighbours that wrap round. The rows may be fewer or shorter than `n`.
#[inline(never)]
fn wraps(a: &Rows, out: &mut Rows, n: usize, log: &mut Vec<usize>) {
    for y in 0..n {
        for x in 0..n {
            let mut live = 0;
            for dy in [n - 1, 0, 1] {
                for dx in [n - 1, 0, 1] {
                    if (dy, dx) != (0, 0) && a[(y + dy) % n][(x + dx) % n] & 1 == 1 { live += 1; }
                }
            }
            out[y][x] = live;
        }
        log.push(y);
    }
}

/// The same on one row of `w` by `h`, by offsets that may wrap below 0.
#[inline(never)]
fn blurs(a: &[u8], w: usize, h: usize, by: usize, log: &mut Vec<usize>) -> u32 {
    let mut s = 0u32;
    for y in by..h {
        for x in by..w {
            let mut t = 0u32;
            for dy in 0..3 {
                for dx in 0..3 {
                    t += a[(y + dy - by) * w + (x + dx - by)] as u32 * (1 + dx as u32);
                }
            }
            s = s.wrapping_mul(31).wrapping_add(t);
        }
        log.push(y);
    }
    s
}

/// A divisor that nothing tested, in an arm that may never run.
#[inline(never)]
fn divides(a: &[u64], k: u64, over: u64, out: &mut Vec<u64>) {
    for (i, v) in a.iter().enumerate() {
        out.push(i as u64);
        if *v > over {
            out.push(over / k + (over + 7) % k + *v / k);
        }
    }
}

/// A divisor that is tested on some ways to it only.
#[inline(never)]
fn guarded(a: &[u32], k: u32, m: u32, out: &mut Vec<u64>) {
    for v in a {
        let mut s = *v;
        if k != 0 {
            for j in 0..3u32 { s = s.wrapping_add((m + j) / k).wrapping_add(m % k); }
        }
        if *v % 11 == 3 { s ^= m / k; }
        if k > m { s ^= 1000 % k; }
        out.push(s as u64);
    }
}

/// The bound is the divisor, so no turn runs where it is 0. The other divisor is the bound less one.
#[inline(never)]
fn bounds(n: usize, m: usize, out: &mut Vec<u64>) {
    for y in 0..n {
        for x in 0..n {
            let mut s = 0;
            for d in 0..3 { s = s * 7 + (y * 5 + d) % n + (m + d) / n; }
            if x == 2 { s += m / (n - 1) + y % (n - 1); }
            if x + 1 == n { s += m % (n - 2); }
            out.push(s as u64);
        }
    }
}

/// Leaves before the test that would fail.
#[inline(never)]
fn leaves(a: &Rows, y: usize, stop: u8, step: usize, out: &mut Vec<u64>) {
    let mut x = 0;
    while x < 40 {
        let v = a[0][x];
        if v == stop { break; }
        let mut s = 0;
        for d in 0..3 { s += (v as usize + d) * step; }
        if step == 0 { s += 5; }
        if v % 16 == 9 { s += a[y][x] as usize; }
        out.push(s as u64);
        x += 1;
    }
    out.push(x as u64);
}

/// A counter that ends near the largest number.
#[inline(never)]
fn wide(from: usize, to: usize, by: usize, a: &[u8], out: &mut Vec<u64>) {
    let mut x = from;
    while x < to {
        let mut s = 0u64;
        for d in 0..3 { s = s * 3 + a[(x + by + d) % a.len()] as u64; }
        if by == 0 { s += 1; }
        out.push(s);
        x += 1;
    }
}

/// Goes down, and signed divisors stay where they are.
#[inline(never)]
fn down(a: &[i64], k: i64, m: i64, out: &mut Vec<u64>) {
    let mut i = a.len();
    while i > 0 {
        i -= 1;
        let mut s = a[i];
        for d in 0..3 { s = s.wrapping_add((m - d) / k); }
        if a[i] > 0 && k > 0 { s ^= m % k; }
        out.push(s as u64);
    }
}

/// Which rows are asked for changes with each turn of the loop outside.
#[inline(never)]
fn picks(a: &Rows, which: &[usize], n: usize, out: &mut Vec<u64>) {
    for w in which.windows(3) {
        let mut s = 0u64;
        for x in 0..n {
            for k in 0..3 { s = s * 5 + a[w[k]][x] as u64; s %= 1_000_003; }
            if w[0] == 0 { s += 1; }
            if w[2] >= w[1] { s += a[w[2] - w[1]][x] as u64; }
        }
        out.push(s);
    }
}

fn main() {
    let case: usize = std::env::args().nth(1).unwrap().parse().unwrap();
    let (way, k) = (case % 9, case / 9);
    let mut r = 0x9e3779b97f4a7c15u64 ^ (case as u64) << 7;
    let mut next = |below: u64| { r ^= r << 13; r ^= r >> 7; r ^= r << 17; r % below };
    let n = [5, 0, 1, 2, 3, 8, 13, 24, 40, 17][k % 10];
    let rows: Rows = (0..n + (k / 10) % 3).map(|_| (0..40).map(|_| next(256) as u8).collect()).collect();
    let mut log = Vec::new();
    let mut out: Vec<u64> = Vec::new();
    match way {
        0 => {
            let mut a: Rows = rows.iter().take(n).map(|r| r[..n].to_vec()).collect();
            let mut to = vec![vec![0u8; n]; n];
            match k % 7 { 1 if n > 2 => { a.pop(); } 2 if n > 3 => { a[n / 2].pop(); } 3 if n > 1 => { to.pop(); } 4 if n > 4 => { to[n - 2].pop(); } _ => {} }
            wraps(&bb(a), &mut to, bb(n), &mut log);
            println!("{to:?}");
        }
        1 => {
            let (w, h) = (n + 2, 3 + k % 9);
            let a: Vec<u8> = (0..w * (h + 2) - [0, 0, 1, w, 2 * w + 3][k % 5]).map(|_| next(256) as u8).collect();
            println!("{}", blurs(&bb(a), bb(w), bb(h), bb(k % 3), &mut log));
        }
        2 => {
            let a: Vec<u64> = (0..n).map(|_| next(100)).collect();
            divides(&bb(a), bb([3, 0, 1, 7, 0, u64::MAX][k % 6]), bb([50, 99, 98, 100, 20][k % 5]), &mut out);
        }
        3 => {
            let a: Vec<u32> = (0..n).map(|_| next(100) as u32).collect();
            guarded(&bb(a), bb([0, 5, 1, 0, 90, 0][k % 6]), bb([17, 80, 200][k % 3]), &mut out);
        }
        4 => { bounds(bb(n), bb(1000 + k), &mut out); }
        5 => {
            let mut a = rows; if a.is_empty() { a.push((0..40).map(|x| x * 3).collect()); }
            let (y, step) = (bb(k % 4 + a.len() * (k % 3) / 2), bb(k % 3));
            let stop = a[0][(k * 7) % 40];
            leaves(&bb(a), y, stop, step, &mut out);
        }
        6 => {
            let a: Vec<u8> = (0..n).map(|_| next(256) as u8).collect();
            let far = [30, usize::MAX, usize::MAX - 2, 1 << 40][k % 4];
            wide(bb(far - 25), bb(far), bb([0, 1, 3, 2][k / 4 % 4]), &bb(a), &mut out);
        }
        7 => {
            let a: Vec<i64> = (0..n).map(|_| next(100) as i64 - 50).collect();
            down(&bb(a), bb([0, -1, 3, -7, 1][k % 5]), bb([100, i64::MIN + 2, -3][k % 3]), &mut out);
        }
        _ => {
            let which: Vec<usize> = (0..9).map(|_| next(rows.len().max(1) as u64 + (k % 13 == 5) as u64) as usize).collect();
            picks(&bb(rows), &bb(which), bb([40, 40, 41, 7][k % 4]), &mut out);
        }
    }
    println!("{log:?} {out:?}");
}
