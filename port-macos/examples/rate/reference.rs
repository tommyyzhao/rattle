// SPDX-License-Identifier: Apache-2.0
//! Independent reference using exact widened products.
use std::io::{self, BufRead, Write};

fn main() -> io::Result<()> {
    let mut out = io::BufWriter::new(io::stdout().lock());
    for line in io::stdin().lock().lines() {
        let line = line?;
        let mut fields = line.split_ascii_whitespace().map(str::parse::<u64>);
        let (Some(Ok(n)), Some(Ok(d)), Some(Ok(limit)), None) =
            (fields.next(), fields.next(), fields.next(), fields.next())
        else {
            return Err(io::ErrorKind::InvalidInput.into());
        };
        let result = if d == 0 || limit > 1_000_000 {
            2
        } else {
            u8::from(u128::from(n) * 1_000_000 <= u128::from(d) * u128::from(limit))
        };
        out.write_all(&[result])?;
    }
    out.flush()
}
