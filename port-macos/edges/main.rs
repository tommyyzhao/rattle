// What -O3 for arm64 rewrites, at the edges: `edges.py` compares this program with rustc's build of the same text.
// The first argument picks a case. A sum that overflows has to panic, and none other may.
use std::hint::black_box;

fn mix(mut x: u64) -> u64 {
    x = x.wrapping_add(0x9e3779b97f4a7c15);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

/// A number near an edge, more often than not.
fn edge(i: u64) -> u64 {
    let (x, k) = (mix(i), mix(i ^ 0x5555) % 64);
    match mix(i ^ 0xaaaa) % 8 {
        0 => x >> k,
        1 => 1 << k,
        2 => (1u64 << k).wrapping_sub(1),
        3 => u64::MAX << k,
        4 => (i64::MAX as u64).wrapping_add(x % 5).wrapping_sub(2),
        5 => x % 3,
        _ => x,
    }
}

const FLOATS: [f64; 40] = [
    0.0, -0.0, 0.5, -0.5, 0.999, -0.999, 1.0, -1.0, 1.5, -1.5, 126.9, 127.0, 128.0, -128.0, -128.9, -129.0, 255.0, 255.9, 256.0,
    32767.5, -32768.5, 65535.9, 65536.0, 2147483646.5, 2147483647.0, 2147483648.0, -2147483648.0, -2147483649.0, 4294967295.0,
    4294967296.0, 9223372036854774784.0, 9223372036854775808.0, -9223372036854775808.0, -9223372036854777856.0,
    18446744073709549568.0, 18446744073709551616.0, 1e300, -1e300, f64::INFINITY, f64::NEG_INFINITY,
];

#[inline(never)]
fn casts() {
    let mut all: Vec<f64> = FLOATS.to_vec();
    all.push(f64::NAN);
    all.push(-f64::NAN);
    for i in 0..400 { all.push(f64::from_bits(mix(i))); }
    for &x in &all {
        let y = black_box(x) as f32;
        println!("{} {} {} {} {} {} {} {}", x as i8, x as u8, x as i16, x as u16, x as i32, x as u32, x as i64, x as u64);
        println!("{} {} {} {} {} {} {} {}", y as i8, y as u8, y as i16, y as u16, y as i32, y as u32, y as i64, y as u64);
    }
    // In lanes
    let singles: Vec<f32> = all.iter().map(|&x| x as f32).collect();
    let mut ints = vec![0i32; all.len()];
    for (o, &x) in ints.iter_mut().zip(&singles) { *o = x as i32; }
    println!("{:?}", ints);
    for (o, &x) in ints.iter_mut().zip(&all) { *o = x as i32; }
    println!("{:?}", ints);
    let mut words = vec![0u32; all.len()];
    for (o, &x) in words.iter_mut().zip(&singles) { *o = x as u32; }
    println!("{:?}", words);
    let mut bytes = vec![0u8; all.len()];
    for (o, &x) in bytes.iter_mut().zip(&singles) { *o = x as u8; }
    println!("{:?}", bytes);
    let mut longs = vec![0i64; all.len()];
    for (o, &x) in longs.iter_mut().zip(&all) { *o = x as i64; }
    println!("{:?}", longs);
}

#[inline(never)]
fn compares() {
    let mut all: Vec<f64> = FLOATS.to_vec();
    all.push(f64::NAN);
    let mut a = 0u64;
    for &x in &all {
        for &y in &all {
            let bits = (x < y) as u64 | ((x <= y) as u64) << 1 | ((x > y) as u64) << 2 | ((x >= y) as u64) << 3 | ((x == y) as u64) << 4
                | ((x != y) as u64) << 5 | (!(x < y) as u64) << 6 | (!(x >= y) as u64) << 7;
            let picked = if x < y { 1 } else if x > y { 2 } else if x == y { 3 } else { 4 };
            let low = if x < y { x } else { y };
            let high = if x >= y { x } else { y };
            a = mix(a ^ bits ^ picked << 9 ^ low.to_bits() ^ high.to_bits().rotate_left(7));
        }
        print!("{:x} ", a);
        println!("{} {}", x.partial_cmp(&1.0).is_none(), x.partial_cmp(&0.0).map_or(9, |o| o as i32));
    }
    let singles: Vec<f32> = all.iter().map(|&x| x as f32).collect();
    let (mut least, mut most) = (1e9f32, -1e9f32);
    for &x in &singles { least = least.min(x); most = most.max(x); }
    println!("{} {} {} {}", least, most, singles.iter().filter(|&&x| x < 1.0).count(), singles.iter().filter(|&&x| !(x < 1.0)).count());
    let picked: Vec<f32> = singles.iter().map(|&x| if x > 1.0 { x } else { -1.0 }).collect();
    println!("{:?}", picked);
}

#[inline(never)]
fn long_divisions() {
    for i in 0..3000u64 {
        let n = (edge(i * 3) as u128) << 64 | edge(i * 3 + 1) as u128;
        let d = edge(i * 3 + 2) as u128 | if i % 5 == 0 { (edge(i + 9) as u128) << 64 } else { 0 };
        if d != 0 { println!("{} {}", n / d, n % d); }
        let (n, d) = (n as i128, d as i128);
        if d != 0 && (n != i128::MIN || d != -1) { println!("{} {}", n / d, n % d); }
        let (a, b, m) = (edge(i), edge(i + 1), edge(i + 2) | 1);
        println!("{} {}", (a as u128 * b as u128 % m as u128) as u64, a % m);
    }
}

#[inline(never)]
fn sum_unsigned(first: u64, v: &[u32]) -> u64 { let mut s = first; for &x in v { s += ((x >> 3 & 0xff) + (x & 7)) as u64; } s }
#[inline(never)]
fn sum_distances(first: u64, a: &[u8], b: &[u8]) -> u64 { let mut s = first; for (x, y) in a.iter().zip(b) { s += x.abs_diff(*y) as u64; } s }
#[inline(never)]
fn sum_quotients(first: u64, v: &[u32]) -> u64 { let mut s = first; for &x in v { s += (x / 10 + x % 7) as u64; } s }
#[inline(never)]
fn sum_bits(first: u64, v: &[u64]) -> u64 { let mut s = first; for &x in v { s += (x.leading_zeros() + x.trailing_zeros() + x.count_ones()) as u64; } s }
#[inline(never)]
fn sum_signed(first: i64, v: &[i32]) -> i64 { let mut s = first; for &x in v { s += x as i64; } s }
#[inline(never)]
fn sum_small(first: i64, v: &[i32]) -> i64 { let mut s = first; for &x in v { s += (x % 8 + x / 4) as i64; } s }
#[inline(never)]
fn sum_less(first: i64, v: &[i32]) -> i64 { let mut s = first; for &x in v { s -= x as i64 * 3 - 1; } s }
#[inline(never)]
fn sum_words(first: i32, v: &[i16]) -> i32 { let mut s = first; for &x in v { s += x as i32; } s }
#[inline(never)]
fn sum_products(first: i64, a: &[i32], b: &[i32]) -> i64 { let mut s = first; for (x, y) in a.iter().zip(b) { s += *x as i64 * *y as i64; } s }
#[inline(never)]
fn sum_two(first: (u64, i64), v: &[i16]) -> (u64, i64) { let (mut s, mut t) = first; for &x in v { s += x.unsigned_abs() as u64; t += x as i64; } (s, t) }

fn main() {
    let case: usize = std::env::args().nth(1).map_or(0, |a| a.parse().unwrap());
    match case {
        0 => return casts(),
        1 => return compares(),
        2 => return long_divisions(),
        _ => {}
    }
    // The sum's start is as far from the end of its type as the parts come to, give or take one.
    let (kind, by) = ((case - 3) / 8, (case - 3) % 8);
    let n = [5usize, 40, 5000, 70001][by % 4];
    let words: Vec<u32> = (0..n as u64).map(|i| mix(i) as u32).collect();
    let longs: Vec<u64> = (0..n as u64).map(edge).collect();
    let bytes: Vec<u8> = (0..n as u64).map(|i| mix(i) as u8).collect();
    let others: Vec<u8> = (0..n as u64).map(|i| mix(i + 99) as u8).collect();
    let up = |x: u32| (x >> 1) as i32;
    let rising: Vec<i32> = words.iter().map(|&x| up(x)).collect();
    let falling: Vec<i32> = words.iter().map(|&x| -up(x)).collect();
    let mixed: Vec<i32> = words.iter().map(|&x| x as i32).collect();
    let shorts: Vec<i16> = words.iter().map(|&x| (x >> 17) as i16).collect();
    let over = by / 4;
    println!("start");
    match kind {
        0 => { let all = sum_unsigned(0, &words); println!("{} {}", all, sum_unsigned(u64::MAX - all + over as u64, &words)); }
        1 => { let all = sum_distances(0, &bytes, &others); println!("{} {}", all, sum_distances(u64::MAX - all + over as u64, &bytes, &others)); }
        2 => { let all = sum_quotients(0, &words); println!("{} {}", all, sum_quotients(u64::MAX - all + over as u64, &words)); }
        3 => { let all = sum_bits(0, &longs); println!("{} {}", all, sum_bits(u64::MAX - all + over as u64, &longs)); }
        4 => { let all = sum_signed(0, &rising); println!("{} {}", all, sum_signed(i64::MAX - all + over as i64, &rising)); }
        5 => { let all = sum_signed(0, &falling); println!("{} {}", all, sum_signed(i64::MIN - all - over as i64, &falling)); }
        6 => { println!("{} {}", sum_signed(over as i64, &mixed), sum_small(-(over as i64), &mixed)); println!("{}", sum_small(i64::MAX - 3 + over as i64, &mixed)); }
        7 => { let all = sum_less(0, &falling); println!("{} {}", all, sum_less(i64::MAX - all + over as i64, &falling)); }
        8 => { let all = sum_words(0, &shorts); println!("{} {}", all, sum_words(i32::MAX - all + over as i32, &shorts)); }
        9 => { let all = sum_products(0, &rising, &falling); println!("{}", all); println!("{}", sum_products(i64::MIN - all - over as i64, &rising, &falling)); }
        10 => { let (s, t) = sum_two((0, 0), &shorts); println!("{} {}", s, t); println!("{:?}", sum_two((u64::MAX - s, i64::MAX - t + over as i64), &shorts)); }
        11 => { let (s, t) = sum_two((0, 0), &shorts); println!("{} {}", s, t); println!("{:?}", sum_two((u64::MAX - s + over as u64, i64::MIN), &shorts)); }
        _ => {}
    }
}
