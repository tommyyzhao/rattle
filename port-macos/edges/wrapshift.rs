// SPDX-License-Identifier: Apache-2.0
//! A 32-bit shift must wrap at 32 even when lowered to a 64-bit instruction.
//! Keep the input and the count dynamic, and print each result separately.

#[inline(never)]
fn shifts(wide: u64, count: u32) {
    let low = wide as u32;
    println!(
        "{} {} {} {}",
        low.wrapping_shl(count),
        low.wrapping_shr(count),
        wide.wrapping_shl(count),
        wide.wrapping_shr(count)
    );
}

fn main() {
    let case: usize = std::env::args().nth(1).unwrap().parse().unwrap();
    let wide = [
        0u64,
        1,
        u64::MAX,
        0x8000_0000_8000_0000,
        0xffff_ffff_0000_0000,
        0x0000_0000_ffff_ffff,
        0xaaaa_aaaa_5555_5555,
        0x1234_5678_9abc_def0,
    ][case];
    for count in 0..130 {
        shifts(wide, count);
    }
    shifts(wide, 0x8000_0020);
    shifts(wide, u32::MAX);
}
