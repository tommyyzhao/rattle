// SPDX-License-Identifier: Apache-2.0
// Access the same stack slots by constant offsets and by a runtime index.
// Cross the signed byte, pair and scaled single-register offset limits.
#[inline(never)]
fn change(words: &mut [u64], bytes: &mut [u8], i: usize, j: usize) -> (u64, u8) {
    let old = (words[i], bytes[j]);
    words[i] = old.0 + 1000;
    bytes[j] = old.1 + 100;
    old
}

#[inline(never)]
fn probe(i: usize, j: usize, seed: u64) {
    let mut w = [0u64; 4129];
    let mut b = [0u8; 4097];
    w[0] = seed;
    w[31] = seed + 1;
    w[32] = seed + 2;
    w[63] = seed + 3;
    w[64] = seed + 4;
    // The optimizing generator can place its base 32 words into w.
    w[95] = seed + 5;
    w[96] = seed + 6;
    w[4095] = seed + 7;
    w[4096] = seed + 8;
    w[4127] = seed + 9;
    w[4128] = seed + 10;
    b[0] = 1;
    b[239] = 2;
    b[240] = 3;
    b[255] = 4;
    b[256] = 5;
    b[4095] = 6;
    b[4096] = 7;
    let (word, byte) = change(&mut w, &mut b, i, j);
    println!("{} {}", word, byte);
    println!("{} {} {} {} {} {} {}", w[0], w[31], w[32], w[63], w[64], w[95], w[96]);
    println!("{} {} {} {}", w[4095], w[4096], w[4127], w[4128]);
    println!("{} {} {} {} {} {} {}", b[0], b[239], b[240], b[255], b[256], b[4095], b[4096]);
}

fn main() {
    let case: usize = std::env::args().nth(1).unwrap().parse().unwrap();
    let words = [0, 31, 32, 63, 64, 95, 96, 4095, 4096, 4127, 4128];
    let bytes = [0, 239, 240, 255, 256, 4095, 4096];
    probe(words[case / 7], bytes[case % 7], (1u64 << 40) + case as u64);
}
