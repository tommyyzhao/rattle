// SPDX-License-Identifier: Apache-2.0
// Divisions of which the quotient, the rest, both or neither are read, by words that are only known when the program
// runs. The first argument picks a loop and a type, then the numbers.
use std::hint::black_box as bb;

macro_rules! divides {
    ($m:ident, $t:ty) => {
        mod $m {
            /// Newton's root: only the quotient, and what is divided stays.
            #[inline(never)]
            pub fn root(v: $t) -> $t {
                let mut x = v;
                let mut y = v / 2 + 1;
                while y < x {
                    x = y;
                    y = (x / 2) + (v / x) / 2;
                    if y == 0 {
                        break;
                    }
                }
                x
            }

            /// Euclid's: only the rest.
            #[inline(never)]
            pub fn common(mut a: $t, mut b: $t) -> $t {
                while b != 0 {
                    (a, b) = (b, a % b);
                }
                a
            }

            /// Digits: both, and the quotient is divided next.
            #[inline(never)]
            pub fn digits(mut a: $t, by: $t, out: &mut Vec<$t>) -> $t {
                let mut n = 0;
                while a != 0 && n < 70 {
                    out.push(a % by);
                    a = a / by;
                    n += 1;
                }
                a
            }

            /// Both, and what is divided and what divides are read after.
            #[inline(never)]
            pub fn all(a: &[$t], b: &[$t], out: &mut Vec<$t>) {
                for (a, b) in a.iter().zip(b) {
                    let (q, r) = (*a / *b, *a % *b);
                    out.push(q ^ *a);
                    out.push(r ^ *b);
                    out.push(q.wrapping_mul(*b).wrapping_add(r));
                }
            }

            /// The quotient is read on one way only, and the rest on the other.
            #[inline(never)]
            pub fn either(a: &[$t], b: $t, k: $t) -> ($t, $t) {
                let (mut s, mut t) = (k, k);
                for a in a {
                    let (q, r) = (a.wrapping_div(b), a.wrapping_rem(b));
                    if *a > k {
                        s = s.wrapping_add(q);
                    } else {
                        t ^= r;
                    }
                }
                (s, t)
            }

            /// Divides a constant, and asks only whether it can.
            #[inline(never)]
            pub fn asks(a: &[$t], k: $t) -> ($t, usize) {
                let (mut s, mut n) = (k, 0);
                for a in a {
                    match k.checked_div(*a) {
                        Some(q) => s ^= q,
                        None => n += 1,
                    }
                    if (100 as $t).checked_rem(*a).is_some() {
                        n += 3;
                    }
                }
                (s, n)
            }
        }
    };
}
divides!(b, u8);
divides!(c, i8);
divides!(d, u16);
divides!(e, i16);
divides!(f, u32);
divides!(g, i32);
divides!(h, u64);
divides!(i, i64);

macro_rules! run {
    ($m:ident, $t:ty, $which:expr, $v:expr, $show:expr) => {{
        let v: Vec<$t> = $v.iter().map(|x| *x as $t).collect();
        let bits: u32 = <$t>::BITS;
        let small: Vec<$t> = $v.iter().map(|x| (*x >> (x % 64)) as $t).collect();
        let mut out: Vec<$t> = Vec::new();
        for k in 0..40usize {
            let (a, b) = (bb(v[k]), bb(small[k + 7]));
            match $which {
                0 => out.push($m::root(a & (<$t>::MAX))),
                1 => out.push($m::common(a >> 1, b >> 1)),
                2 => {
                    let by = (b >> 1) | 2;
                    let left = $m::digits(a, if by as i128 <= 1 { 3 } else { by }, &mut out);
                    out.push(left);
                }
                3 => $m::all(bb(&v[..k]), bb(&small[40..80].iter().map(|x| *x | 2).collect::<Vec<_>>()), &mut out),
                4 => {
                    let (s, t) = $m::either(bb(&v[..k]), b | 1, a);
                    out.extend([s, t]);
                }
                5 => {
                    let (s, n) = $m::asks(bb(&small[..k]), a);
                    out.extend([s, n as $t]);
                }
                _ => $m::all(bb(&v[..k]), bb(&small[k..]), &mut out),
            }
            $show(&out.iter().map(|x| *x as u64).collect::<Vec<_>>());
            if out.len() > bits as usize * 8 {
                out.clear();
            }
        }
    }};
}

fn main() {
    let case: usize = std::env::args().nth(1).unwrap().parse().unwrap();
    let (which, of, turn) = (case / 40, case / 5 % 8, case % 5);
    let mut seed = 0x9E37_79B9_7F4A_7C15u64.wrapping_mul(turn as u64 * 8 + of as u64 + 1);
    let v: Vec<u64> = (0..100)
        .map(|_| {
            seed ^= seed << 13;
            seed ^= seed >> 7;
            seed ^= seed << 17;
            match seed >> 60 {
                0 => u64::MAX,
                1 => 1 << (seed % 64),
                _ => seed,
            }
        })
        .collect();
    let show = |all: &[u64]| {
        println!("{} {:x}", all.len(), all.iter().fold(7, |h: u64, x| h.wrapping_mul(0x100_0000_01b3).rotate_left(9) ^ x));
    };
    match of {
        0 => run!(b, u8, which, v, show),
        1 => run!(c, i8, which, v, show),
        2 => run!(d, u16, which, v, show),
        3 => run!(e, i16, which, v, show),
        4 => run!(f, u32, which, v, show),
        5 => run!(g, i32, which, v, show),
        6 => run!(h, u64, which, v, show),
        _ => run!(i, i64, which, v, show),
    }
}
