# SPDX-License-Identifier: Apache-2.0
"""Repeat Vibe Work's stateful Rattle app with independent live pipe inputs.

Run python3 check-pipe.py /path/to/extracted-zip from this repository.
The sample compiled in Vibe to a 730453-byte Wasm application with digest
376a2772d4353da11cd060d1700ab5bd39bf81f38a75de15ff85b8d8a97ebe64.
"""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from replay_checks import exchange

source = """use std::io::{self, BufRead};

#[unconfined]
fn main() {
    let mut input = io::stdin().lock();
    let mut line = String::new();
    let mut records = 0u64;
    let mut total = 0u64;
    loop {
        line.clear();
        let n = input.read_line(&mut line).unwrap();
        if n == 0 { break; }
        records = records + 1u64;
        let bytes = line.len() as u64;
        total = total + bytes;
        println!("{} {} {}", records, bytes, total);
    }
}
"""
cli = Path(sys.argv[1]).resolve() / "rattle.mjs"


def replay(app, records):
    command = ["node", cli, "run", "--stdin", app]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, bufsize=0) as child:
        try:
            total = 0
            for number, data in enumerate(records, 1):
                total += len(data)
                answer = f"{number} {len(data)} {total}\n".encode()
                exchange(child, data, answer, 20, final=number == len(records))
            print(len(records), "records,", total, "bytes matched")
        finally:
            if child.poll() is None:
                child.kill()


with tempfile.TemporaryDirectory() as folder:
    main = Path(folder) / "main.rt"
    app = main.with_suffix(".wasm")
    main.write_bytes(source.encode())
    subprocess.run(["node", cli, "compile", main, app], check=True, timeout=420)
    print(sha256(app.read_bytes()).hexdigest(), "app.wasm")
    records = [b"\n", b"\r\n", b"abc\r\n", b"one\0two\n", "héllo\n".encode(),
               "日本語\n".encode(), "emoji 🎉\n".encode()]
    records.extend(b"x" * (n - 1) + b"\n" for n in [65536, 65537, 70001])
    records.extend(b"a" * (n - 1) + "🌲\n".encode() for n in range(4093, 4105))
    replay(app, records + [b"unterminated line"])
    replay(app, [b"first\n", b"second"])
