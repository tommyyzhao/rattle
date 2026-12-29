// SPDX-License-Identifier: Apache-2.0
//! Independent reference using exact widened products.
use std::io::{self, Read, Write};
use std::process::ExitCode;

fn main() -> ExitCode {
    let mut input = String::new();
    if io::stdin().read_to_string(&mut input).is_err() {
        return ExitCode::FAILURE;
    }
    let mut out = Vec::new();
    for line in input.lines() {
        let mut fields = line.split_ascii_whitespace().map(str::parse::<u64>);
        let (Some(Ok(n)), Some(Ok(d)), Some(Ok(limit)), None) =
            (fields.next(), fields.next(), fields.next(), fields.next())
        else {
            return ExitCode::from(2);
        };
        let result = if d == 0 || limit > 1_000_000 {
            2
        } else {
            u8::from(u128::from(n) * 1_000_000 <= u128::from(d) * u128::from(limit))
        };
        out.push(result);
    }
    let mut stdout = io::stdout().lock();
    match stdout.write_all(&out).and_then(|_| stdout.flush()) {
        Ok(()) => ExitCode::SUCCESS,
        Err(_) => ExitCode::FAILURE,
    }
}
