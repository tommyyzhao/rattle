// SPDX-License-Identifier: Apache-2.0
// Calls by way of `dyn` and of function pointers, whose words have to change registers on the way: floats, structs of
// two words, units and results that are floats. The argument picks a shape of call and the numbers.
use std::hint::black_box as bb;

#[derive(Clone, Copy, Debug, PartialEq)]
struct Pair(f64, f64);
#[derive(Clone, Copy, Debug, PartialEq)]
struct Mixed(u64, f64);
#[derive(Clone, Copy, Debug, PartialEq)]
struct Halves(f32, u8, i16);
#[derive(Clone, Copy, Debug, PartialEq)]
struct One(f64);
#[derive(Clone, Copy, Debug, PartialEq)]
struct Big(u64, u64, u64, f64);

trait Calls {
    fn float(&self) -> f64;
    fn single(&self, x: f32) -> f32;
    fn mixed(&mut self, a: u64, x: f64, b: u8, y: f32, c: i64) -> f64;
    fn slice(&self, all: &[f64], k: usize) -> f64;
    fn text(&mut self, a: &str, b: &str) -> usize;
    fn unit(&mut self, u: (), x: f64, v: ()) -> u64;
    fn pair(&self, p: Pair, q: Mixed) -> Pair;
    fn halves(&self, h: Halves, o: One) -> Halves;
    fn big(&self, b: Big, x: f64) -> Big;
    fn many(&self, a: f64, b: u64, c: f64, d: u64, e: f64, f: u64, g: f64, h: u64) -> f64;
    fn floats(&self, a: f64, b: f64, c: f64, d: f64, e: f64) -> f64;
    fn maybe(&self, x: Option<f64>, k: Option<u64>) -> Option<f64>;
    fn deep(&self, all: &[Box<dyn Calls>], n: u64, x: f64) -> f64;
    fn stops(&self, x: f64, k: usize) -> f64;
    fn swaps(&self, b: &[u64], a: &[u64], x: f64) -> u64;
    fn wide(&self, x: u128, y: f64) -> u128;
}

struct A { k: u64, x: f64 }
struct B { all: Vec<f64>, n: u64 }
struct C;

impl Calls for A {
    fn float(&self) -> f64 { self.x * 3.0 }
    fn single(&self, x: f32) -> f32 { x - self.x as f32 }
    fn mixed(&mut self, a: u64, x: f64, b: u8, y: f32, c: i64) -> f64 {
        self.k = self.k.wrapping_mul(31) ^ a ^ b as u64;
        self.x + x * 2.0 - y as f64 + c as f64
    }
    fn slice(&self, all: &[f64], k: usize) -> f64 { all[k] - self.x }
    fn text(&mut self, a: &str, b: &str) -> usize { self.k += 1; a.len() * 100 + b.len() }
    fn unit(&mut self, _: (), x: f64, _: ()) -> u64 { self.x = x; self.k }
    fn pair(&self, p: Pair, q: Mixed) -> Pair { Pair(p.1 - q.1, p.0 + q.0 as f64 + self.x) }
    fn halves(&self, h: Halves, o: One) -> Halves { Halves(h.0 + o.0 as f32, h.1 ^ self.k as u8, h.2.wrapping_add(7)) }
    fn big(&self, b: Big, x: f64) -> Big { Big(b.2, b.0, b.1 ^ self.k, b.3 / x) }
    fn many(&self, a: f64, b: u64, c: f64, d: u64, e: f64, f: u64, g: f64, h: u64) -> f64 {
        a + 2.0 * c + 3.0 * e + 5.0 * g + (b ^ (d << 1) ^ (f << 2) ^ (h << 3)) as f64
    }
    fn floats(&self, a: f64, b: f64, c: f64, d: f64, e: f64) -> f64 { a - 2.0 * b + 3.0 * c - 5.0 * d + 7.0 * e + self.x }
    fn maybe(&self, x: Option<f64>, k: Option<u64>) -> Option<f64> {
        match (x, k) { (Some(x), Some(k)) => Some(x + k as f64), (Some(x), None) => Some(-x), (None, Some(_)) => None, _ => Some(self.x) }
    }
    fn deep(&self, all: &[Box<dyn Calls>], n: u64, x: f64) -> f64 {
        if n == 0 { return x; }
        let y = all[n as usize % all.len()].deep(all, n - 1, x * 1.0625);
        y - self.x + x
    }
    fn stops(&self, x: f64, k: usize) -> f64 { let a = [x, self.x, 3.0]; a[k] }
    fn swaps(&self, b: &[u64], a: &[u64], x: f64) -> u64 { a[0] * 1000 + b[0] + b.len() as u64 * 7 + a.len() as u64 + x as u64 }
    fn wide(&self, x: u128, y: f64) -> u128 { x.rotate_left(self.k as u32 % 128) ^ y.to_bits() as u128 }
}

impl Calls for B {
    fn float(&self) -> f64 { self.all.iter().sum() }
    fn single(&self, x: f32) -> f32 { self.all.iter().fold(x, |s, x| s * 0.5 + *x as f32) }
    fn mixed(&mut self, a: u64, x: f64, b: u8, y: f32, c: i64) -> f64 {
        self.n += 1;
        self.all.push(x);
        x / (1.0 + a as f64) + b as f64 * y as f64 - c as f64
    }
    fn slice(&self, all: &[f64], k: usize) -> f64 { all.iter().zip(&self.all).map(|(a, b)| a * b).sum::<f64>() + k as f64 }
    fn text(&mut self, a: &str, b: &str) -> usize { self.n += (a == b) as u64; b.len() * 100 + a.len() }
    fn unit(&mut self, _: (), x: f64, _: ()) -> u64 { self.n ^ x.to_bits() }
    fn pair(&self, p: Pair, q: Mixed) -> Pair { Pair(p.0 * q.1, p.1 * self.n as f64 - q.0 as f64) }
    fn halves(&self, h: Halves, o: One) -> Halves { Halves(o.0 as f32, h.1, h.2 ^ h.0 as i16) }
    fn big(&self, b: Big, x: f64) -> Big { Big(b.0 + self.n, b.1, b.2, b.3 - x) }
    fn many(&self, a: f64, b: u64, c: f64, d: u64, e: f64, f: u64, g: f64, h: u64) -> f64 {
        (a - c) * (e - g) + (b * 3 + d * 5 + f * 7 + h * 11) as f64 + self.n as f64
    }
    fn floats(&self, a: f64, b: f64, c: f64, d: f64, e: f64) -> f64 { (a * b - c) * d - e }
    fn maybe(&self, x: Option<f64>, k: Option<u64>) -> Option<f64> { x.or(k.map(|k| k as f64 / 2.0)) }
    fn deep(&self, all: &[Box<dyn Calls>], n: u64, x: f64) -> f64 {
        if n < 2 { return x + self.n as f64; }
        all[(n * 7) as usize % all.len()].deep(all, n - 1, x + 1.0) * 0.5 + all[n as usize % all.len()].deep(all, n - 2, x)
    }
    fn stops(&self, x: f64, k: usize) -> f64 { let all = self.all.as_slice(); x + all[k] }
    fn swaps(&self, b: &[u64], a: &[u64], x: f64) -> u64 { b[b.len() - 1] * 1000 + a[a.len() - 1] - x as u64 }
    fn wide(&self, x: u128, y: f64) -> u128 { x.wrapping_mul(self.n as u128 + 3) + y as u128 }
}

impl Calls for C {
    fn float(&self) -> f64 { -0.0 }
    fn single(&self, x: f32) -> f32 { x }
    fn mixed(&mut self, _: u64, x: f64, _: u8, _: f32, _: i64) -> f64 { x }
    fn slice(&self, _: &[f64], k: usize) -> f64 { k as f64 }
    fn text(&mut self, _: &str, b: &str) -> usize { b.len() }
    fn unit(&mut self, _: (), _: f64, _: ()) -> u64 { 0 }
    fn pair(&self, p: Pair, _: Mixed) -> Pair { p }
    fn halves(&self, h: Halves, _: One) -> Halves { h }
    fn big(&self, b: Big, _: f64) -> Big { b }
    fn many(&self, _: f64, _: u64, _: f64, _: u64, _: f64, _: u64, g: f64, h: u64) -> f64 { g + h as f64 }
    fn floats(&self, _: f64, _: f64, _: f64, _: f64, e: f64) -> f64 { e }
    fn maybe(&self, x: Option<f64>, _: Option<u64>) -> Option<f64> { x }
    fn deep(&self, _: &[Box<dyn Calls>], n: u64, x: f64) -> f64 { x - n as f64 }
    fn stops(&self, x: f64, k: usize) -> f64 { if k > 3 { panic!("stopped at {k} with {x}") } x }
    fn swaps(&self, b: &[u64], _: &[u64], _: f64) -> u64 { b.len() as u64 }
    fn wide(&self, x: u128, _: f64) -> u128 { x }
}

// By pointer, with results of each kind.
fn add(x: f64, y: f64) -> f64 { x + y }
fn less(x: f64, y: f64) -> f64 { x - 2.0 * y }
fn root(x: f64, y: f64) -> f64 { (x * x + y * y).sqrt() }
fn stop(x: f64, y: f64) -> f64 { if x > 6.0 { panic!("{x} and {y}") } y }
fn turns(p: Pair, k: u64) -> f32 { (p.0 - p.1) as f32 * k as f32 }
fn keeps(p: Pair, k: u64) -> f32 { (p.0 + k as f64) as f32 }
fn down(f: fn(f64, u64) -> f64, x: f64, n: u64) -> f64 { if n == 0 { x } else { f(x, n) } }
fn halve(x: f64, n: u64) -> f64 { down(bb(third), x / 2.0, n - 1) + 1.0 }
fn third(x: f64, n: u64) -> f64 { x + down(bb(halve), x / 3.0, n - 1) }

#[inline(never)]
fn folds(f: &dyn Fn(f64, f64) -> f64, all: &[f64]) -> f64 {
    // What is live round the call has to outlast it.
    let (mut s, mut t, mut n) = (0.5, 1.5, 0u64);
    for (i, x) in all.iter().enumerate() {
        let y = f(s, *x);
        t = t * 0.75 + y;
        s = y - s;
        n = n.wrapping_mul(33) ^ i as u64 ^ y.to_bits();
    }
    s + t + (n % 1000) as f64
}

fn main() {
    let case: u64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let (way, k) = (case % 20, case / 20);
    let x = bb(k as f64 * 1.25 - 2.0);
    let floats: Vec<f64> = (0..k + 3).map(|i| i as f64 * 0.5 - x).collect();
    let mut all: Vec<Box<dyn Calls>> = Vec::new();
    for i in 0..5 + k {
        match (i + k) % 3 {
            0 => all.push(Box::new(A { k: i * 77 + k, x: x + i as f64 })),
            1 => all.push(Box::new(B { all: floats[..(i as usize % floats.len())].to_vec(), n: i })),
            _ => all.push(Box::new(C)),
        }
    }
    let mut all = bb(all);
    let count = all.len();
    for turn in 0..3 * count {
        let i = (turn * 7 + k as usize) % count;
        let (u, y) = (turn as u64 * 3 + k, x + turn as f64 * 0.375);
        match way {
            0 => println!("{:?}", all[i].float()),
            1 => println!("{:?}", all[i].single(y as f32)),
            2 => println!("{:?}", all[i].mixed(u, y, u as u8, x as f32, -(u as i64))),
            3 => println!("{:?}", all[i].slice(&floats, turn)),
            4 => println!("{:?}", all[i].text(&"abcdefghij"[..turn % 9], &"0123456789"[turn % 9..])),
            5 => println!("{:?}", all[i].unit((), y, ())),
            6 => println!("{:?}", all[i].pair(Pair(x, y), Mixed(u, y * 2.0))),
            7 => println!("{:?}", all[i].halves(Halves(y as f32, u as u8, -(u as i16)), One(x))),
            8 => println!("{:?}", all[i].big(Big(u, u * 2, u * 3, y), x)),
            9 => println!("{:?}", all[i].many(x, u, y, u + 1, x + 1.0, u + 2, y + 1.0, u + 3)),
            10 => println!("{:?}", all[i].floats(x, y, x + 1.0, y + 2.0, x * y)),
            11 => println!("{:?}", all[i].maybe((turn % 2 == 0).then_some(y), (turn % 3 == 0).then_some(u))),
            12 => println!("{:?}", all[i].deep(&all, turn as u64 % 14, y)),
            13 => println!("{:?}", all[i].stops(y, turn / 3)),
            14 => println!("{:?}", all[i].swaps(&[u, u + 1, u + 2], &[u * 2, 5], 2.0)),
            15 => println!("{:?}", all[i].wide((u as u128) << 60 | 12345, y)),
            16 => {
                let f: fn(f64, f64) -> f64 = bb([add, less, root, stop][turn % 4]);
                println!("{:?} {:?}", f(x, y), folds(&f, &floats));
            }
            17 => {
                let f: fn(Pair, u64) -> f32 = bb([turns, keeps][turn % 2]);
                println!("{:?} {:?}", f(Pair(x, y), u), f(Pair(y, x), u + 1));
            }
            18 => println!("{:?} {:?}", halve(y, 1 + turn as u64 * 2), third(x, 2 + turn as u64)),
            _ => {
                let mut calls = 0;
                let s = folds(&|a, b| a * 0.5 + b * x + y, &floats);
                let mut f = |a: f64| { calls += 1; a + y };
                let g: &mut dyn FnMut(f64) -> f64 = bb(&mut f);
                println!("{s:?} {:?} {:?} {calls}", g(x), g(1.0));
            }
        }
    }
}
