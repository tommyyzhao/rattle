// SPDX-License-Identifier: Apache-2.0
//! Five keys allow at most fifteen table entries. Probe both sides of
//! that boundary, a range ending at u64::MAX, and aliased low words.
use std::hint::black_box;

macro_rules! cases {
    ($name:ident, $ty:ty, $a:literal, $b:literal, $c:literal, $d:literal, $e:literal) => {
        #[inline(never)]
        fn $name(key: $ty, salt: u64) -> u64 {
            match key {
                $a => 11 + salt * salt,
                $b => 700 - salt,
                $c => 1000 + (salt ^ 31),
                $d => 2000 + 5 * salt,
                $e => 3000 + salt * salt * salt,
                _ => 10000 + salt,
            }
        }
    };
}

cases!(fifteen, u64, 0, 1, 5, 10, 14);
cases!(sixteen, u64, 0, 1, 5, 10, 15);
cases!(top, u64, 0xffff_ffff_ffff_fff1, 0xffff_ffff_ffff_fff2, 0xffff_ffff_ffff_fff6,
       0xffff_ffff_ffff_fffb, 0xffff_ffff_ffff_ffff);
cases!(low, u128, 0, 1, 5, 10, 14);
cases!(high, u128, 0x1_0000_0000_0000_0000, 0x1_0000_0000_0000_0001, 0x1_0000_0000_0000_0005,
       0x1_0000_0000_0000_000a, 0x1_0000_0000_0000_000e);

fn main() {
    let index: u64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let salt = black_box(index + 1);
    let key = black_box(index);
    let near_max = (u64::MAX - 16).wrapping_add(key);
    let small = key as u128;
    let large = small + (1u128 << 64);
    println!("{} {} {} {} {} {} {} {}", fifteen(key, salt), sixteen(key, salt), top(near_max, salt),
             low(small, salt), low(large, salt), high(small, salt), high(large, salt),
             low(small + (1u128 << 127), salt));
}
