// SPDX-License-Identifier: Apache-2.0
// Mixed signedness makes operand order observable in a dot instruction.
// Check both orders, tails and unaligned starts against rustc.
#[inline(never)]
fn signed_first(w: &[i8], x: &[u8]) -> i32 {
    assert_eq!(w.len(), x.len());
    let mut sum = 0;
    for i in 0..w.len() {
        sum += w[i] as i32 * x[i] as i32;
    }
    sum
}

#[inline(never)]
fn unsigned_first(x: &[u8], w: &[i8]) -> i32 {
    assert_eq!(x.len(), w.len());
    let mut sum = 0;
    for i in 0..x.len() {
        sum += x[i] as i32 * w[i] as i32;
    }
    sum
}

// Each mixed product fits i16, but two adjacent products can overflow it.
// Sign-extend before adding, even when both bytes are at their limits.
#[inline(never)]
fn widened_products(w: &[i8], x: &[u8]) -> i32 {
    assert_eq!(w.len(), x.len());
    let mut sum = 0i32;
    for i in 0..w.len() {
        let product = (w[i] as i16).wrapping_mul(x[i] as i16);
        sum = sum.wrapping_add(product as i32);
    }
    sum
}

// Fitting both operands in i16 does not justify widening the multiply.
// In particular, 255 * 255 must contribute -511 here, not 65025.
#[inline(never)]
fn wrapped_products(a: &[u8], b: &[u8]) -> i32 {
    assert_eq!(a.len(), b.len());
    let mut sum = 0i32;
    for i in 0..a.len() {
        let product = (a[i] as i16).wrapping_mul(b[i] as i16);
        sum = sum.wrapping_add(product as i32);
    }
    sum
}

#[inline(never)]
fn halves(w: &[i16], x: &[u16]) -> i64 {
    assert_eq!(w.len(), x.len());
    let mut sum = 0;
    for i in 0..w.len() {
        sum += w[i] as i64 * x[i] as i64;
    }
    sum
}

// The first product beyond each limit overflows i32. An opposite tail
// brings the mathematical sum back in range, but must not hide that panic.
fn boundary(case: usize) {
    let (limit, first, last) = if case < 3 {
        (65793, -128i8, 127i8)
    } else {
        (66311, 127i8, -128i8)
    };
    let mut w = vec![first; limit];
    if case % 3 != 0 {
        w.push(first);
    }
    if case % 3 == 2 {
        w.push(last);
        w.push(last);
    }
    let x = vec![255; w.len()];
    if case < 3 {
        println!("{}", signed_first(&w, &x));
    } else {
        println!("{}", unsigned_first(&x, &w));
    }
}

fn main() {
    let case: usize = std::env::args().nth(1).unwrap().parse().unwrap();
    let lengths = [0, 1, 3, 4, 7, 8, 9, 15, 16, 17, 31, 32, 33, 63, 64, 65, 127, 128, 129,
                   65535, 65536, 65537];
    if case >= 5 * lengths.len() {
        return boundary(case - 5 * lengths.len());
    }
    let n = lengths[case % lengths.len()];
    let pattern = case / lengths.len();
    let offset = pattern % 2;
    let mut w = Vec::new();
    let mut x = Vec::new();
    let mut h = Vec::new();
    let mut y = Vec::new();
    for i in 0..n + offset {
        let (a, b) = match pattern {
            0 => (-128i8, 255u8),
            1 => (127, 255),
            2 => (if i % 2 == 0 { -128 } else { 127 }, 255),
            3 => (-1, if i % 3 == 0 { 128 } else { 1 }),
            _ => ((i * 73 + 91) as i8, (i * 151 + 35) as u8),
        };
        w.push(a);
        x.push(b);
        h.push(if a < 0 { i16::MIN } else { i16::MAX });
        y.push(b as u16 * 257);
    }
    let (w, x) = (&w[offset..], &x[offset..]);
    println!("{} {} {}", signed_first(w, x), unsigned_first(x, w), halves(&h[offset..], &y[offset..]));
    println!("{} {}", widened_products(w, x), wrapped_products(x, x));
}
