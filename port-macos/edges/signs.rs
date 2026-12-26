// SPDX-License-Identifier: Apache-2.0
// Floats that are negated or lose their sign, alone, in pairs and in lanes, by operators and by their bits. All is
// printed as bits, so that a zero's sign counts, and what is no number has its own. The argument picks the numbers.
use std::hint::black_box as bb;

macro_rules! signs {
    ($m:ident, $f:ty, $u:ty, $top:expr) => {
        mod $m {
            #[derive(Clone, Copy)]
            pub struct Body { pub x: $f, pub y: $f, pub vx: $f, pub vy: $f, pub n: u32 }

            /// In arms of a loop, by constants that stay.
            #[inline(never)]
            pub fn bounce(all: &mut [Body], turns: usize) {
                for _ in 0..turns {
                    for p in all.iter_mut() {
                        p.x += p.vx * 0.25; p.y += p.vy * 0.25;
                        if p.x < 0.0 || p.x > 1.0 { p.vx = -p.vx * 0.875; }
                        if p.y < 0.0 { p.y = -p.y; p.vy = -p.vy * 0.5; }
                        if p.vx.abs() < 0.01 { p.n += 1; }
                    }
                }
            }
            #[inline(never)]
            pub fn each(a: &[$f], out: &mut Vec<$u>) {
                for x in a { out.push((-*x).to_bits()); out.push(x.abs().to_bits()); out.push((-x.abs()).to_bits()); }
            }
            #[inline(never)]
            pub fn lanes(a: &mut [$f], b: &[$f]) {
                for (a, b) in a.iter_mut().zip(b) { *a = -*a * *b - b.abs(); }
            }
            /// By the bits, as other code writes it.
            #[inline(never)]
            pub fn bits(a: &[$f], k: $u) -> ($u, $u, $u) {
                let (mut s, mut t, mut u) = (0, 0, 0);
                for x in a {
                    s ^= <$f>::from_bits(x.to_bits() ^ $top).to_bits().rotate_left(3);
                    t ^= (<$f>::from_bits(x.to_bits() & ($top - 1)) * 0.5).to_bits();
                    u ^= <$f>::from_bits((x.to_bits() ^ k) & ($top - 1)).to_bits().wrapping_mul(7);
                }
                (s, t, u)
            }
            #[inline(never)]
            pub fn pair(p: ($f, $f), q: ($f, $f)) -> ($f, $f) { (-(p.0 - q.0), -(p.1 - q.1)) }
            #[inline(never)]
            pub fn far(p: ($f, $f), q: ($f, $f)) -> $f { (p.0 - q.0).abs() + (p.1 - q.1).abs() }
            #[inline(never)]
            pub fn chain(x: $f, y: $f, k: u32) -> $f {
                let a = if k % 3 == 0 { -x } else { x };
                let b = if k % 2 == 0 { y.abs() } else { -y };
                -(a * b) + -a - b.copysign(x)
            }
        }
    };
}
signs!(singles, f32, u32, 1u32 << 31);
signs!(doubles, f64, u64, 1u64 << 63);

/// The masks of a single, on the bits of doubles.
#[inline(never)]
fn mixed(a: &[f64], out: &mut Vec<u64>) {
    for w in a.windows(2) {
        let (x, y) = (w[0] + 0.1, w[1] * 1.7);
        let (p, q) = (f64::from_bits(x.to_bits() ^ 1 << 31), f64::from_bits(y.to_bits() & 0x7fff_ffff));
        out.push((p + y).to_bits()); out.push(p.to_bits()); out.push(q.to_bits());
    }
}

fn main() {
    let case: u64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let mut r = 0x9e3779b97f4a7c15u64 ^ case << 9;
    let mut next = || { r ^= r << 13; r ^= r >> 7; r ^= r << 17; r };
    let wide: Vec<f64> = (0..3 + case as usize % 29).map(|i| match (next() + i as u64) % 9 {
        0 => 0.0, 1 => -0.0, 2 => f64::INFINITY, 3 => f64::from_bits(0x7ff8_0000_0000_1234), 4 => f64::from_bits(0xfff8_0000_0000_4321), 5 => -1e-310,
        _ => (next() % 4000) as f64 / 1000.0 - 2.0,
    }).collect();
    let thin: Vec<f32> = wide.iter().map(|x| if x.is_nan() { f32::from_bits(0x7fc0_0123 | (x.to_bits() >> 63 << 31) as u32) } else { *x as f32 }).collect();
    macro_rules! run { ($m:ident, $f:ty, $a:expr) => {{
        let a: Vec<$f> = bb($a);
        let mut out = Vec::new();
        $m::each(&a, &mut out);
        println!("{out:x?}");
        let k = next() as _;
        println!("{:x?}", $m::bits(&a, bb(k)));
        // A sum of two that are no numbers may keep either, so these take numbers only.
        let b: Vec<$f> = a.iter().map(|x| if x.is_finite() { *x } else { 1.5 }).collect();
        let mut c = b.clone(); c.reverse();
        $m::lanes(&mut c, &b);
        println!("{:x?}", c.iter().map(|x| x.to_bits()).collect::<Vec<_>>());
        let mut bodies: Vec<$m::Body> = b.windows(3).map(|w| $m::Body { x: w[0], y: w[1], vx: w[2], vy: -w[0], n: 0 }).collect();
        $m::bounce(&mut bodies, bb(20));
        for p in &bodies { println!("{:x} {:x} {:x} {:x} {}", p.x.to_bits(), p.y.to_bits(), p.vx.to_bits(), p.vy.to_bits(), p.n); }
        for (i, w) in b.windows(3).enumerate() {
            let (p, q) = ((w[0], w[1]), (w[1], w[2]));
            let d = $m::pair(p, q);
            println!("{:x} {:x} {:x} {:x}", d.0.to_bits(), d.1.to_bits(), $m::far(p, q).to_bits(), $m::chain(w[0], w[2], i as u32).to_bits());
        }
    }}; }
    let mut out = Vec::new();
    let plain: Vec<f64> = wide.iter().map(|x| if x.is_finite() { *x } else { 2.5 }).collect();
    mixed(&bb(plain), &mut out);
    println!("{out:x?}");
    run!(singles, f32, thin);
    run!(doubles, f64, wide);
}
