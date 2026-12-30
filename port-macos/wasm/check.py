# SPDX-License-Identifier: Apache-2.0
"""Check a portable bundle from source through a second Node process."""
from hashlib import sha256
from math import gcd
import os
from pathlib import Path
import subprocess
import sys
import tempfile

cli = Path(sys.argv[1]).resolve() / 'rattle.mjs'


def node(*args, check=True, env=None):
    return subprocess.run(['node', cli, *args], check=check, env=env,
                          capture_output=True, text=True)


with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    source = root / 'sample.rt'
    source.write_text(node('example').stdout)
    if source.read_bytes() != Path(__file__).with_name('sample.rt').read_bytes():
        raise ValueError('stale example')
    app = root / 'sample.wasm'
    result = node('compile', source, app, check=False)
    if result.returncode:
        sys.exit(result.stderr)
    print(app.name, app.stat().st_size, sha256(app.read_bytes()).hexdigest(), flush=True)
    for n in (0, 1, 10, 50, 100):
        a, b = 0, 1
        for _ in range(n + 1):
            a, b = b, a + b
        expected = f"sum({n}) = {(a - 1) % 2**64}\n"
        actual = node('run', app, str(n)).stdout
        if actual != expected:
            raise ValueError(f"expected {expected!r}, got {actual!r}")
        print(actual, end="", flush=True)

    bad = root / 'bad.wasm'
    source.write_text('fn main() { let x: u64 = true; }\n')
    result = node('compile', source, bad, check=False)
    if (result.returncode != 1 or bad.exists() or
            'expected `u64`, found `bool`' not in result.stderr):
        sys.exit('wrong rejection: ' + repr(result))
    print('type mismatch rejected without producing an artifact')

    # Keep the two sources byte-identical to the independent Vibe Work run.
    main = root / 'calc.rt'
    math = root / 'math.rt'
    main.write_text(
        'mod math; #[unconfined] fn main() { let mut args = std::env::try_args().unwrap(); '
        'args.next(); let a: u64 = args.next().unwrap().parse().unwrap(); '
        'let b: u64 = args.next().unwrap().parse().unwrap(); println!("{}", math::gcd(a, b)); }\n')
    math.write_text(
        'pub fn gcd(mut x: u64, mut y: u64) -> u64 { while y != 0 { let r = x % y; x = y; y = r; } x }\n')
    calc = root / 'calc.wasm'
    result = node('compile', main, calc, math, check=False, env={**os.environ, 'RATTLE_SLOW': '1'})
    if result.returncode:
        sys.exit(result.stderr)
    print(calc.name, calc.stat().st_size, sha256(calc.read_bytes()).hexdigest(), flush=True)
    for a, b in ((48, 18), (0, 0), (2**64-1, 2**32-1), (1134903170, 701408733)):
        actual = node('run', calc, str(a), str(b)).stdout
        expected = f"{gcd(a, b)}\n"
        if actual != expected:
            raise ValueError(f"gcd({a}, {b}): expected {expected!r}, got {actual!r}")
        print(f"gcd({a}, {b}) = {actual}", end="", flush=True)
