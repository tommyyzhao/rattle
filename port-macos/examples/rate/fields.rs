// SPDX-License-Identifier: Apache-2.0
//! Decode signed adjustments and unsigned counters from the low bits of wire words.
use std::io::{self, Read, Write};

macro_rules! decoder {
    ($name:ident, $signed:ty, $unsigned:ty) => {
        #[inline(never)]
        fn $name(words: &[u64]) -> u8 {
            #[inline(never)]
            fn adjustment(n: $signed) -> i64 {
                n as i64
            }
            #[inline(never)]
            fn counter(n: $unsigned) -> u64 {
                n as u64
            }
            let value = words[0] as $signed;
            let floor = words[1] as $signed;
            let used = words[2] as $unsigned;
            let limit = words[3] as $unsigned;
            if value < floor || adjustment(value) > words[4] as i64 {
                2
            } else if used <= limit && counter(used) <= words[5] {
                1
            } else {
                0
            }
        }
    };
}

decoder!(decode8, i8, u8);
decoder!(decode16, i16, u16);
decoder!(decode32, i32, u32);
decoder!(decode64, i64, u64);

fn main() {
    let mut data = String::new();
    io::stdin().read_to_string(&mut data).unwrap();
    let mut output = Vec::new();
    for line in data.lines() {
        let mut fields = line.split_ascii_whitespace();
        let width = fields.next().unwrap();
        let mut words = [0u64; 6];
        for word in &mut words {
            *word = fields.next().unwrap().parse().unwrap();
        }
        assert!(fields.next().is_none());
        output.push(match width {
            "8" => decode8(&words),
            "16" => decode16(&words),
            "32" => decode32(&words),
            "64" => decode64(&words),
            _ => panic!("unsupported field width"),
        });
    }
    io::stdout().write_all(&output).unwrap();
}
