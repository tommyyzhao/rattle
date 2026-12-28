// SPDX-License-Identifier: Apache-2.0
//! An overloaded comparison can have effects even when its result is unused.
//! Print operand order so a skipped, repeated or reordered call is visible.

struct Key(u8, char);

impl PartialEq for Key {
    fn eq(&self, other: &Self) -> bool {
        println!("compare {} {}", self.1, other.1);
        self.0 == other.0
    }
}

#[inline(never)]
fn by_value(a: Key, b: Key) -> bool {
    a == b
}

#[inline(never)]
fn by_ref(a: &Key, b: &Key) -> bool {
    a == b
}

fn main() {
    let case: u8 = std::env::args().nth(1).unwrap().parse().unwrap();
    let a = Key(case & 1, 'a');
    let b = Key((case >> 1) & 1, 'b');
    let c = Key((case >> 2) & 1, 'c');
    let scalar = a.0 == b.0;
    println!("scalar {scalar}");
    let _ = a == b;
    let same = by_ref(&b, &a);
    let both = a == b && b == c;
    let either = a == b || b == c;
    // Inequality must invoke eq once and negate its result.
    let different = c != a;
    let owned = by_value(a, b);
    println!("results {same} {both} {either} {different} {owned}");
}
