#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise selective linking against a real dylib and a late Mach-O install name."""
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
compiler = Path(os.environ.get('RATTLE', here / 'build/rattle-a64')).resolve()
image = Path(os.environ.get('IMAGE', here / 'build/libantt_link.dylib')).resolve()
hello = here.parent / 'rattle/tests/programs/hello'

with tempfile.TemporaryDirectory() as tmp:
    dst = Path(tmp)
    def build(*options):
        return subprocess.run([sys.executable, here / 'native.py', dst, 'hello', '-O3',
            '--extra', f'hello={hello}/src/main.rt,core,std', *options], cwd=here,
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
