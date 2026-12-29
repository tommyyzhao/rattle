#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise selective linking, Mach-O install names and calls through dylib adapters."""
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

if not __debug__:
    raise SystemExit("Run this test with Python assertions enabled")

here = Path(__file__).resolve().parent
compiler = Path(os.environ.get('RATTLE', here / 'build/rattle-a64')).resolve()
image = Path(os.environ.get('IMAGE', here / 'build/libantt_link.dylib')).resolve()
hello = here.parent / 'rattle/tests/programs/hello'

with tempfile.TemporaryDirectory() as tmp:
    dst = Path(tmp)
    def build(*options, name='hello', source=hello / 'src/main.rt'):
        return subprocess.run([sys.executable, here / 'native.py', dst, name, '-O3',
            '--extra', f'{name}={source},core,std', *options], cwd=here,
            env={**os.environ, 'RATTLE': str(compiler)}, capture_output=True, text=True)

    plain = build()
    if plain.returncode:
        sys.exit(plain.stdout + plain.stderr)
    exe = dst / 'hello'
    expected = exe.read_bytes()
    # A skipped load command moves LC_ID_DYLIB beyond the initial read.
    late = dst / 'late.dylib'
    header = struct.pack('<8I', 0xfeedfacf, 0x100000c, 0, 6, 2, 65568, 0, 0)
    late.write_bytes(header + struct.pack('<II', 0x1b, 65536) + bytes(65528)
                     + struct.pack('<6I8s', 0xd, 32, 24, 0, 0, 0, b'late'))
    for library in (image, late):
        exe.unlink()
        linked = build('--image', library)
        if linked.returncode:
            sys.exit(linked.stdout + linked.stderr)
        assert exe.read_bytes() == expected
        subprocess.run(['codesign', '-v', exe], check=True)
        assert subprocess.check_output([exe]) == (hello / 'output').read_bytes()
    late.write_bytes(header)
    failed = build('--image', late)
    assert failed.returncode and 'valid ELF' in failed.stdout + failed.stderr
    assert exe.read_bytes() == expected and not list(dst.glob('*.partial'))
    print('Selective link, late install name and malformed image passed')

    # Unlike hello, this needs adapters. Even a declaration with no calls
    # occupies a slot before the function we invoke through a pointer.
    library = dst / 'libslots.dylib'
    subprocess.run(['clang', '-dynamiclib', '-x', 'c', '-', '-o', library,
                    '-install_name', library], check=True, input=b"""
        int slot_unused(int x) { return x - 1; }
        int slot_called(int x) { return x + 1; }
    """)
    source = dst / 'src/main.rt'
    source.parent.mkdir()
    source.write_text("""#![dialect(Rust)]
unsafe extern "C" {
    fn slot_unused(x: i32) -> i32;
    fn slot_called(x: i32) -> i32;
}
fn main() {
    let f: unsafe extern "C" fn(i32) -> i32 = slot_called;
    println!("{}", unsafe { f(41) });
}
""")
    linked = build('--image', library, name='slots', source=source)
    if linked.returncode:
        sys.exit(linked.stdout + linked.stderr)
    exe = dst / 'slots'
    subprocess.run(['codesign', '-v', exe], check=True)
    imports = subprocess.check_output(['xcrun', 'dyld_info', '-imports', exe], text=True)
    slots = [word for word in imports.split() if word.startswith('_slot_')]
    assert slots == ['_slot_unused', '_slot_called'], slots
    assert subprocess.check_output([exe]) == b'42\n'

    # Even a callback unreachable from main must be diagnosed before pruning.
    expected = exe.read_bytes()
    with source.open('a') as f:
        f.write("""
#[unsafe(no_mangle)]
pub extern "C" fn unused_callback(x: i32) -> i32 { x }
""")
    failed = build('--image', library, name='slots', source=source)
    assert failed.returncode and 'C may call `unused_callback`' in failed.stdout + failed.stderr, failed
    assert exe.read_bytes() == expected and not list(dst.glob('*.partial'))
    print('Dylib import order, function pointer and unused callback diagnostic passed')
