// SPDX-License-Identifier: Apache-2.0
//! Observe which writes precede a checked failure in a nested call.
//! Test every possible failing frame, then one successful return at each depth.

#[inline(never)]
fn descend(depth: usize, last: usize, fail: usize, value: &mut u8) {
    *value = if depth == fail { 255 } else { depth as u8 };
    println!("enter {depth} {}", *value);
    *value += 1;
    if depth < last {
        descend(depth + 1, last, fail, value);
    }
    println!("leave {depth} {}", *value);
    *value += 1;
}

fn main() {
    let mut case: usize = std::env::args().nth(1).unwrap().parse().unwrap();
    for last in 0..=12 {
        if case < last + 2 {
            let mut value = 0;
            descend(0, last, case, &mut value);
            println!("done {value}");
            return;
        }
        case -= last + 2;
    }
}
