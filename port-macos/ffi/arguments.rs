// SPDX-License-Identifier: Apache-2.0
// One source for rustc and Rattle. All the C routines are fixed-arity imports.
#[repr(C)]
struct Wrapped(u128);
#[repr(C)]
struct Single(f32);
#[repr(C)]
struct Triple(f32, f32, f32);
#[repr(C)]
struct Mixed(f64, i32);
#[repr(C)]
struct Pair(u64, u64);
#[repr(C)]
struct Three([u8; 3]);
#[repr(C)]
struct Bytes([u8; 17]);
#[repr(C)]
struct Words(u64, u64, u64);

unsafe extern "C" {
    safe fn odd(first: u64, n: u128, last: u64) -> u128;
    safe fn wrapped(first: u64, n: Wrapped, last: u64) -> u128;
    safe fn last_pair(a: i32, b: i32, c: i32, d: i32, e: i32, n: u128, tail: u64) -> u128;
    safe fn whole_word(a: i32, b: i32, c: i32, d: i32, e: i32, f: i32, g: i32, h: i32,
                       left: u8, three: Three, right: u8) -> i32;
    safe fn spill(a: f32, b: f32, c: f32, d: f32, e: f32, f: f32, g: f32, t: Triple, tail: f32) -> f32;
    safe fn packed(a: f32, b: f32, c: f32, d: f32, e: f32, f: f32, g: f32, h: f32,
                   head: f32, middle: Single, tail: f32) -> f32;
    safe fn bytes17(seed: u8) -> Bytes;
    safe fn words7(a: u64, b: u64, c: u64, d: u64, e: u64, f: u64, g: u64, w: Words, tail: u64) -> Words;
    safe fn words8(a: u64, b: u64, c: u64, d: u64, e: u64, f: u64, g: u64, h: u64,
                   w: Words, tail: u64) -> Words;
    safe fn scale(it: Mixed, by: i32) -> Mixed;
    safe fn after_five(a: i32, b: i32, c: i32, d: i32, e: i32, pair: Pair, last: u64) -> u64;
    safe fn ninth(a: f64, b: f64, c: f64, d: f64, e: f64, f: f64, g: f64, h: f64, i: f64, times: i32) -> f64;
    safe fn negated(a: i32, b: i32, c: i32, d: i32, e: i32, f: i32, g: i32, wide: i128) -> i128;
}

fn main() {
    let n = (1u128 << 100) + 12345;
    println!("odd {}", odd(3, n, 5) == n + 53);
    println!("wrapped {}", wrapped(3, Wrapped(n), 5) == n + 53);
    println!("last_pair {}", last_pair(1, 2, 3, 4, 5, n, 6) == n + 75);
    let three = Three([10, 11, 12]);
    println!("whole_word {}", whole_word(1, 2, 3, 4, 5, 6, 7, 8, 9, three, 13) == 121);
    let t = Triple(8.0, 9.0, 10.0);
    println!("spill {}", spill(1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, t, 11.0) == 182.0);
    println!("packed {}", packed(1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, Single(10.0), 11.0) == 109.0);
    let bytes = bytes17(32);
    let mut exact = true;
    for i in 0..17 {
        exact = exact && bytes.0[i] == 32 + (i as u8) * 13;
    }
    println!("bytes17 {}", exact);
    let Mixed(weight, count) = scale(Mixed(1.5, -2), 3);
    println!("mixed {}", weight == 4.5 && count == -6);
    println!("pair {}", after_five(1, 2, 3, 4, 5, Pair(2, 3), 4) == 4335);
    println!("ninth {}", ninth(1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 2.5, 2) == 5.0);
    println!("stack128 {}", negated(1, 2, 3, 4, 5, 6, 7, 1 << 100) == 7 - (1 << 100));
    let (mut seven, mut eight) = (true, true);
    for bit in 0..64 {
        let lo = 1u64 << bit;
        let mid = !lo;
        let hi = lo ^ 0x5555_aaaa_3333_cccc;
        let tail = (lo >> 1) ^ 0x1234_5678_9abc_def0;
        let h = (lo << 1) ^ 0x8000_0000_0000_0080;
        let x = words7(1, 2, 4, 8, 16, 32, 64, Words(lo, mid, hi), tail);
        let y = words8(1, 2, 4, 8, 16, 32, 64, h, Words(lo, mid, hi), tail);
        seven = seven && x.0 == (mid ^ 0x421) && x.1 == (hi ^ 0x2108) && x.2 == (lo ^ 64 ^ tail);
        eight = eight && y.0 == (mid ^ h ^ 0x421) && y.1 == (hi ^ 0x2108) && y.2 == (lo ^ 64 ^ tail);
    }
    println!("words7 {}", seven);
    println!("words8 {}", eight);
}
