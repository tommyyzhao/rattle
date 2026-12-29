// SPDX-License-Identifier: Apache-2.0
//! Products must wrap in each lane. A shift across a pair of lanes would
//! carry into the neighbour, and a shared shift requires equal factors.

macro_rules! products {
    ($name:ident, $word:ty, $($factor:expr),+) => {
        #[inline(never)]
        fn $name(input: &[$word], output: &mut [$word]) {
            let factors: &[$word] = &[$($factor),+];
            for (i, (x, y)) in input.iter().zip(output.iter_mut()).enumerate() {
                *y = x.wrapping_mul(factors[i % factors.len()]);
            }
        }
    }
}

products!(twice32, u32, 2);
products!(high32, u32, 1 << 31);
products!(mixed32, u32, 2, 4, 2, 2);
products!(halves32, u32, 2, 2, 4, 4);
products!(other32, u32, 0, 1, 3, 1 << 31);
products!(twice64, u64, 2);
products!(high64, u64, 1 << 63);
products!(mixed64, u64, 2, 4);
products!(other64, u64, 0, 1, 3, 1 << 63);

// Keep the literal visible to the vectorizer. The factor-table loop above
// can stay scalar even when this one emits a two-lane shift by 63.
#[inline(never)]
fn indexed_high64(input: &[u64], output: &mut [u64]) {
    for i in 0..input.len() {
        output[i] = input[i].wrapping_mul(1u64 << 63);
    }
}

fn main() {
    let case: usize = std::env::args().nth(1).unwrap().parse().unwrap();
    let words = [0u64, 1, u64::MAX, 3, 1 << 31, 1 << 63, 0x8000_0001, 0x1234_5678_9abc_def0];
    // Include a partial final vector. Rotate the high bits through every lane.
    let wide: Vec<u64> = (0..67).map(|i| words[(i + case) % 8]).collect();
    let narrow: Vec<u32> = wide.iter().map(|&x| x as u32).collect();
    macro_rules! run {
        ($input:expr, $($f:ident),+) => {{
            $(
                let mut output = vec![0; $input.len()];
                $f(&$input, &mut output);
                for value in output {
                    println!("{}", value);
                }
            )+
        }}
    }
    run!(narrow, twice32, high32, mixed32, halves32, other32);
    run!(wide, twice64, high64, mixed64, other64);

    // Vary the two slice offsets independently. Print both guard words too.
    let src = (case / 2) % 2;
    let dst = 1 + (case / 4) % 2;
    for n in [0usize, 1, 3, 4, 5, 15, 16, 17, 63, 64, 65, 66] {
        let mut out = [7u64; 69];
        indexed_high64(&wide[src..src + n], &mut out[dst..dst + n]);
        for value in &out[dst - 1..dst + n + 1] {
            println!("{}", *value);
        }
    }
}
